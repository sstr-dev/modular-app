"""Shared GitHub request limits and temporary outage protection.

All API workers share counters in the configured tracking Redis. Defaults allow
30 requests/minute, open the circuit after five transient failures for 60 seconds,
and permit three check-job retries. No payloads or exception messages are stored.
"""

from collections.abc import Generator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from functools import lru_cache
from random import uniform
from time import time
from typing import Any

import httpx2
from pydantic import Field
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import ModuleSettings
from app.modules.workers import store


class ResilienceSettings(ModuleSettings):
    GITHUB_REQUESTS_PER_MINUTE: int = Field(default=30, ge=1)
    GITHUB_FAILURE_THRESHOLD: int = Field(default=5, ge=1)
    GITHUB_COOLDOWN_SECONDS: int = Field(default=60, ge=1, le=3600)
    APP_CHECK_MAX_RETRIES: int = Field(default=3, ge=0, le=10)


@lru_cache
def get_settings() -> ResilienceSettings:
    return ResilienceSettings()


class ServiceUnavailable(RuntimeError):
    def __init__(self, reason: str, delay: float = 60):
        super().__init__(reason)
        self.delay = delay


class RetryableCheck(RuntimeError):
    def __init__(self, cause: Exception, attempt: int):
        super().__init__(reason(cause))
        self.delay = max(min(300, 5 * 2**attempt) + uniform(0, 3), retry_after(cause))


def retry_after(exc: Exception) -> float:
    if isinstance(exc, ServiceUnavailable):
        return exc.delay
    if isinstance(exc, httpx2.HTTPStatusError):
        headers = exc.response.headers
        value = headers.get("Retry-After", "0")
        try:
            delay = float(value)
        except ValueError:
            try:
                delay = parsedate_to_datetime(value).timestamp() - time()
            except ValueError, TypeError, OverflowError:
                delay = 0
        if headers.get("x-ratelimit-remaining") == "0":
            try:
                delay = max(
                    delay, float(headers.get("x-ratelimit-reset", "0")) - time()
                )
            except ValueError:
                pass
        return min(3600, max(0, delay))
    return 0


def transient(exc: Exception) -> bool:
    return isinstance(exc, (ServiceUnavailable, httpx2.TransportError)) or (
        isinstance(exc, httpx2.HTTPStatusError)
        and (
            exc.response.status_code in {408, 429, 500, 502, 503, 504}
            or (
                exc.response.status_code == 403
                and exc.response.headers.get("x-ratelimit-remaining") == "0"
            )
        )
    )


def reason(exc: Exception) -> str:
    if isinstance(exc, ServiceUnavailable):
        return str(exc)
    if isinstance(exc, httpx2.TimeoutException):
        return "External service timed out"
    if isinstance(exc, httpx2.TransportError):
        return "External service connection failed"
    if isinstance(exc, httpx2.HTTPStatusError):
        return f"External service returned HTTP {exc.response.status_code}"
    return "Task failed; see application job details or backend logs"


# One atomic admission decision across processes. Redis TTLs avoid clock skew.
ADMIT = """
local blocked = redis.call('TTL', KEYS[1])
if blocked > 0 then return blocked end
local n = redis.call('INCR', KEYS[2])
if n == 1 then redis.call('EXPIRE', KEYS[2], 60) end
if n > tonumber(ARGV[1]) then return math.max(1, redis.call('TTL', KEYS[2])) end
return 0
"""
FAILURE = """
local n = redis.call('INCR', KEYS[1])
redis.call('EXPIRE', KEYS[1], ARGV[2])
if n >= tonumber(ARGV[1]) then
 redis.call('SET', KEYS[2], '1', 'EX', ARGV[2])
 redis.call('DEL', KEYS[1])
end
"""


def _eval(redis: Redis, script: str, keys: list[str], *args: int) -> int:
    """Run a Lua script returning an integer (synchronous client)."""
    value = redis.eval(script, len(keys), *keys, *(str(arg) for arg in args))
    if not isinstance(value, int | str):
        raise RedisError("Unexpected script result")
    return int(value)


@contextmanager
def request(
    client: httpx2.Client, url: str, **kwargs: Any
) -> Generator[httpx2.Response]:
    settings = get_settings()
    host = httpx2.URL(url).host
    # API quotas and raw/release downloads have separate budgets.
    group = "api" if host == "api.github.com" else "downloads"
    prefix = store.key(f"external:github:{group}")
    try:
        with store.connection() as redis:
            delay = _eval(
                redis,
                ADMIT,
                [prefix + ":open", prefix + ":rate"],
                settings.GITHUB_REQUESTS_PER_MINUTE,
            )
    except RedisError as exc:
        raise ServiceUnavailable("External service protection unavailable") from exc
    if delay:
        raise ServiceUnavailable(
            "External service temporarily throttled or circuit open", delay
        )
    try:
        with client.stream("GET", url, **kwargs) as response:
            yield response
    except Exception as exc:
        if transient(exc):
            try:
                with store.connection() as redis:
                    _eval(
                        redis,
                        FAILURE,
                        [prefix + ":failures", prefix + ":open"],
                        settings.GITHUB_FAILURE_THRESHOLD,
                        settings.GITHUB_COOLDOWN_SECONDS,
                    )
                    wait = retry_after(exc)
                    if wait:
                        redis.set(prefix + ":open", "1", ex=max(1, int(wait)))
            except RedisError:
                pass  # Preserve the original error and never repeat a completed call.
        raise
    else:
        try:
            with store.connection() as redis:
                redis.delete(prefix + ":failures")
        except RedisError:
            pass

"""Expiring app capabilities; only authenticated owners may extend their lease."""

import hashlib
import secrets
import time
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from app.core.exceptions import DomainError
from app.modules.apps.config import get_settings
from app.workers.config import get_settings as get_worker_settings


class AppSession(BaseModel):
    user_id: uuid.UUID
    app_id: str
    generation: str
    revision: int


def key(ticket: str) -> str:
    digest = hashlib.sha256(ticket.encode()).hexdigest()
    return f"{get_worker_settings().WORKER_TRACKING_PREFIX}:app-sessions:{digest}"


@asynccontextmanager
async def connection() -> AsyncGenerator[Redis]:
    try:
        async with Redis.from_url(
            get_worker_settings().tracking_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
        ) as client:
            yield client
    except RedisError as exc:
        raise DomainError(
            status_code=503, detail="Application sessions unavailable"
        ) from exc


def expired() -> DomainError:
    return DomainError(
        status_code=403, detail="Application session expired; reopen the app"
    )


async def create(record: AppSession) -> tuple[str, int]:
    ticket = secrets.token_urlsafe(32)
    ttl = get_settings().APP_LAUNCH_TTL_SECONDS
    async with connection() as client:
        await client.set(key(ticket), record.model_dump_json(), ex=ttl)
    return ticket, int(time.time()) + ttl


async def read(ticket: str) -> AppSession:
    if len(ticket) != 43 or any(
        not (c.isascii() and (c.isalnum() or c in "-_")) for c in ticket
    ):
        raise expired()
    async with connection() as client:
        value = await client.get(key(ticket))
    if value is None:
        raise expired()
    try:
        return AppSession.model_validate_json(value)
    except ValidationError as exc:
        raise expired() from exc


async def extend(ticket: str) -> int:
    ttl = get_settings().APP_LAUNCH_TTL_SECONDS
    async with connection() as client:
        # EXPIRE never recreates an expired or revoked capability.
        if not await client.expire(key(ticket), ttl):
            raise expired()
    return int(time.time()) + ttl

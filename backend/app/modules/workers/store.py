"""Bounded, expiring monitoring records with atomic task transitions.

No arguments, results, raw exceptions or credentials are stored. Monitoring failures
must never turn completed domain work into a failed operation.
"""

import json
import logging
from collections.abc import Generator
from contextlib import contextmanager
from time import time
from typing import Any, cast

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.workers.config import get_settings

logger = logging.getLogger(__name__)
TERMINAL = {"succeeded", "failed", "cancelled"}

# Terminal states cannot regress. A newer retry attempt can start after retrying.
# Atomic updates also prevent a late publisher event from overwriting execution.
TRANSITION = """
local raw = redis.call('GET', KEYS[1])
local old = raw and cjson.decode(raw) or nil
local new = cjson.decode(ARGV[1])
local terminal = {succeeded=true, failed=true, cancelled=true}
if old and terminal[old.state] then return 0 end
if old and new.attempt and new.attempt < (old.attempt or 0) then return 0 end
if old and new.state == 'queued' then return 0 end
if old and (new.state == 'reserved' or new.state == 'scheduled') and old.state == 'active' and (new.attempt or 0) <= (old.attempt or 0) then return 0 end
if old and new.state == 'retrying' and (new.attempt or 0) < (old.attempt or 0) then return 0 end
if old and old.state == 'active' and new.state == 'active' then
    if old.worker_id and new.worker_id and old.worker_id ~= new.worker_id then return 0 end
    if old.started_at then new.started_at=nil end
end
local record = old or {created_at=tonumber(ARGV[2])}
for k,v in pairs(new) do record[k]=v end
record.updated_at=tonumber(ARGV[2])
redis.call('SET', KEYS[1], cjson.encode(record), 'EX', ARGV[3])
redis.call('ZADD', KEYS[2], ARGV[2], record.id)
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', tonumber(ARGV[2])-tonumber(ARGV[3]))
redis.call('ZREMRANGEBYRANK', KEYS[2], 0, -tonumber(ARGV[4])-1)
redis.call('EXPIRE', KEYS[2], ARGV[3])
redis.call('PUBLISH', KEYS[3], 'task.changed')
return 1
"""
CANCEL = """
local raw=redis.call('GET', KEYS[1])
if not raw then return 0 end
local record=cjson.decode(raw)
local terminal={succeeded=true, failed=true, cancelled=true}
if terminal[record.state] then return 0 end
record.cancel_requested=true
redis.call('SET', KEYS[1], cjson.encode(record), 'KEEPTTL')
redis.call('PUBLISH', KEYS[2], 'task.changed')
return 1
"""


def key(suffix: str) -> str:
    return f"{get_settings().WORKER_TRACKING_PREFIX}:{suffix}"


@contextmanager
def connection() -> Generator[Redis]:
    # Clients never cross a fork or event-loop boundary.
    with Redis.from_url(
        get_settings().tracking_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
        retry=Retry(NoBackoff(), 0),
    ) as client:
        yield client


def task_change(task_id: str, name: str, state: str, **fields: Any) -> None:
    settings = get_settings()
    record = {"id": task_id, "name": name, "state": state, **fields}
    now = time()
    if state in TERMINAL:
        record["finished_at"] = now
    if state in {"active", "succeeded", "cancelled"}:
        record["error"] = None
        record["retry_at"] = None
    if state == "succeeded":
        record["progress"] = 100
    try:
        with connection() as client:
            client.eval(
                TRANSITION,
                3,
                key(f"task:{task_id}"),
                key("tasks"),
                key("events"),
                json.dumps(record),
                str(now),
                str(settings.WORKER_TASK_RETENTION_SECONDS),
                str(settings.WORKER_TRACKING_LIMIT),
            )
    except RedisError:
        logger.warning("Worker task tracking unavailable")


def read_task(task_id: str) -> dict[str, Any] | None:
    with connection() as client:
        raw = cast(str | None, client.get(key(f"task:{task_id}")))
        return json.loads(raw) if raw else None


def request_cancel(task_id: str) -> bool:
    with connection() as client:
        return bool(client.eval(CANCEL, 2, key(f"task:{task_id}"), key("events")))


def is_cancel_requested(task_id: str) -> bool:
    try:
        record = read_task(task_id)
        return bool(record and record.get("cancel_requested"))
    except RedisError:
        logger.warning("Task cancellation status unavailable")
        return False


def publish_worker(record: dict[str, Any]) -> None:
    settings = get_settings()
    with connection() as client, client.pipeline(transaction=True) as pipe:
        pipe.set(
            key(f"worker:{record['id']}"),
            json.dumps(record),
            ex=settings.WORKER_RETENTION_SECONDS,
        )
        if record["state"] == "offline":
            pipe.delete(key(f"lease:{record['id']}"))
        else:
            pipe.set(
                key(f"lease:{record['id']}"), "1", ex=settings.WORKER_LEASE_SECONDS
            )
        pipe.zadd(key("workers"), {record["id"]: record["last_seen"]})
        pipe.zremrangebyscore(
            key("workers"), "-inf", time() - settings.WORKER_RETENTION_SECONDS
        )
        pipe.zremrangebyrank(key("workers"), 0, -settings.WORKER_TRACKING_LIMIT - 1)
        pipe.expire(key("workers"), settings.WORKER_RETENTION_SECONDS)
        pipe.publish(key("events"), "worker.changed")
        pipe.execute()


def read_workers() -> list[dict[str, Any]]:
    with connection() as client:
        ids = cast(
            list[str],
            client.zrevrange(
                key("workers"), 0, get_settings().WORKER_TRACKING_LIMIT - 1
            ),
        )
        if not ids:
            return []
        with client.pipeline(transaction=False) as pipe:
            for worker_id in ids:
                pipe.get(key(f"worker:{worker_id}"))
                pipe.exists(key(f"lease:{worker_id}"))
            replies = pipe.execute()
        result = []
        for raw, alive in zip(replies[::2], replies[1::2], strict=True):
            if raw:
                record = json.loads(raw)
                if not alive:
                    record["state"] = "offline"
                result.append(record)
        return result


def read_tasks() -> list[dict[str, Any]]:
    with connection() as client:
        ids = cast(
            list[str],
            client.zrevrange(key("tasks"), 0, get_settings().WORKER_TRACKING_LIMIT - 1),
        )
        if not ids:
            return []
        records = cast(
            list[str | None], client.mget([key(f"task:{task_id}") for task_id in ids])
        )
        return [json.loads(raw) for raw in records if raw]

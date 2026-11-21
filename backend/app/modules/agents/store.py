"""Bounded Redis receive buffer and expiring presence; no SQL fallback."""

import hashlib
import json
import math
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from time import time
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import WatchError

from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.config import AgentCommsSettings, get_settings
from app.modules.agents.schemas import AgentMessage, CommandInput

# Command buffer: command id -> {record, fingerprint, generation, deadline, retain_until}
type Records = dict[str, dict[str, Any]]

_SNAPSHOT_KEY = """
local function snapshot_key(record)
    if record.type == 'telemetry' then return 'telemetry' end
    -- Printer providers report <plugin>.status and <plugin>.info snapshots.
    if record.type == 'event' and record.topic and
       (string.sub(record.topic, -7) == '.status' or string.sub(record.topic, -5) == '.info') then
        return record.topic .. ':' .. tostring(record.device_id)
    end
    return nil
end
"""
_PRUNE = (
    _SNAPSHOT_KEY
    + """
local expired = redis.call('ZRANGEBYSCORE', KEYS[3], '-inf', ARGV[1])
for _, id in ipairs(expired) do redis.call('HDEL', KEYS[2], id) end
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', ARGV[1])
-- Collapse existing snapshots too, keeping independent printer/topic state.
local latest = {}
for _, id in ipairs(redis.call('ZREVRANGE', KEYS[3], 0, -1)) do
    local row = redis.call('HGET', KEYS[2], id)
    local key = row and snapshot_key(cjson.decode(row).record)
    if key then
        if latest[key] then
            redis.call('HDEL', KEYS[2], id)
            redis.call('ZREM', KEYS[3], id)
        else
            latest[key] = true
        end
    end
end
"""
)
_RECEIVE = (
    """
if redis.call('GET', KEYS[1]) ~= ARGV[2] then return -1 end
"""
    + _PRUNE
    + """
local previous = redis.call('HGET', KEYS[2], ARGV[3])
if previous then
    if cjson.decode(previous).fingerprint == ARGV[4] then return 1 else return 0 end
end
-- Replace snapshots atomically; other events retain their history.
local incoming_key = snapshot_key(cjson.decode(ARGV[5]).record)
if incoming_key then
    for _, id in ipairs(redis.call('ZRANGE', KEYS[3], 0, -1)) do
        local row = redis.call('HGET', KEYS[2], id)
        if row and snapshot_key(cjson.decode(row).record) == incoming_key then
            redis.call('HDEL', KEYS[2], id)
            redis.call('ZREM', KEYS[3], id)
        end
    end
end
redis.call('HSET', KEYS[2], ARGV[3], ARGV[5])
redis.call('ZADD', KEYS[3], ARGV[6], ARGV[3])
local excess = redis.call('ZCARD', KEYS[3]) - tonumber(ARGV[7])
if excess > 0 then
    local removed = redis.call('ZRANGE', KEYS[3], 0, excess - 1)
    for _, id in ipairs(removed) do redis.call('HDEL', KEYS[2], id) end
    redis.call('ZREMRANGEBYRANK', KEYS[3], 0, excess - 1)
end
redis.call('EXPIRE', KEYS[2], ARGV[8])
redis.call('EXPIRE', KEYS[3], ARGV[8])
return 1
"""
)
_READ = (
    _PRUNE
    + """
local ids = redis.call('ZREVRANGE', KEYS[3], 0, tonumber(ARGV[2]) - 1)
local rows = {}
for _, id in ipairs(ids) do
    local row = redis.call('HGET', KEYS[2], id)
    if row then table.insert(rows, row) end
end
return rows
"""
)
_TOUCH = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('EXPIRE', KEYS[1], 70)
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
return 1
"""
_RELEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then redis.call('DEL', KEYS[1]) end
return 1
"""


class AgentStore:
    def __init__(self, redis: Redis, settings: AgentCommsSettings):
        self.redis, self.settings = redis, settings

    @property
    def dashboard_channel(self) -> str:
        return f"{self.settings.AGENT_COMMS_PREFIX}:printer-dashboard:updates"

    async def notify_dashboard(self) -> None:
        # Invalidation only: never publish raw payloads or credentials.
        await self.redis.publish(self.dashboard_channel, "changed")

    async def _eval(self, script: str, keys: list[str], *args: object) -> Any:
        """Run a Lua script; redis-py's async execute_command is untyped."""
        return await self.redis.execute_command(  # type: ignore[no-untyped-call]
            "EVAL", script, len(keys), *keys, *args
        )

    def key(self, agent_id: uuid.UUID, suffix: str) -> str:
        return f"{self.settings.AGENT_COMMS_PREFIX}:{{{agent_id}}}:{suffix}"

    async def claim(self, agent_id: uuid.UUID, session_id: uuid.UUID) -> None:
        async with self.redis.pipeline(transaction=True) as pipeline:
            pipeline.set(self.key(agent_id, "lease"), str(session_id), ex=70)
            pipeline.set(
                self.key(agent_id, "seen"),
                json.dumps(
                    {
                        "session_id": str(session_id),
                        "at": get_datetime_utc().isoformat(),
                    }
                ),
                ex=self.settings.AGENT_COMMS_RETENTION_SECONDS,
            )
            await pipeline.execute()

    async def touch(self, agent_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        value = json.dumps(
            {"session_id": str(session_id), "at": get_datetime_utc().isoformat()}
        )
        return bool(
            await self._eval(
                _TOUCH,
                [self.key(agent_id, "lease"), self.key(agent_id, "seen")],
                str(session_id),
                value,
                self.settings.AGENT_COMMS_RETENTION_SECONDS,
            )
        )

    async def release(self, agent_id: uuid.UUID, session_id: uuid.UUID) -> None:
        await self._eval(_RELEASE, [self.key(agent_id, "lease")], str(session_id))

    async def presence(self, agent_ids: list[uuid.UUID]) -> list[dict[str, Any] | None]:
        if not agent_ids:
            return []
        async with self.redis.pipeline(transaction=False) as pipeline:
            for agent_id in agent_ids:
                pipeline.get(self.key(agent_id, "seen"))
            values = await pipeline.execute()
        return [json.loads(value) if value else None for value in values]

    async def receive(
        self, agent_id: uuid.UUID, session_id: uuid.UUID, message: AgentMessage
    ) -> bool:
        now = get_datetime_utc()
        ttl = self.settings.AGENT_COMMS_RETENTION_SECONDS
        record = {
            "agent_id": str(agent_id),
            "id": str(message.id),
            "type": message.type,
            "topic": message.topic,
            "device_id": str(message.device_id) if message.device_id else None,
            "payload": message.payload,
            "result": None,
            "state": "received",
            "created_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=ttl)).isoformat(),
            "completed_at": None,
        }
        fingerprint = hashlib.sha256(message.model_dump_json().encode()).hexdigest()
        wrapped = json.dumps(
            {"fingerprint": fingerprint, "record": record}, ensure_ascii=False
        )
        result = await self._eval(
            _RECEIVE,
            [
                self.key(agent_id, "lease"),
                self.key(agent_id, "records"),
                self.key(agent_id, "index"),
            ],
            now.timestamp() - ttl,
            str(session_id),
            str(message.id),
            fingerprint,
            wrapped,
            now.timestamp(),
            self.settings.AGENT_COMMS_LIMIT,
            ttl,
        )
        return bool(result == 1)

    async def commands[T](
        self,
        agent_id: uuid.UUID,
        operation: Callable[[Records, datetime], T],
        session_id: uuid.UUID | None = None,
    ) -> T | None:
        """Atomically mutate a bounded command buffer, retrying concurrent writers."""
        key = self.key(agent_id, "commands")
        ttl = self.settings.AGENT_COMMS_RETENTION_SECONDS
        for _ in range(10):
            async with self.redis.pipeline(transaction=True) as pipe:
                try:
                    await pipe.watch(key)
                    if session_id is not None:
                        lease = self.key(agent_id, "lease")
                        await pipe.watch(lease)
                        if await pipe.get(lease) != str(session_id):
                            return None
                    raw = await pipe.get(key)
                    stored: Records = json.loads(raw) if raw else {}
                    now = get_datetime_utc()
                    records = {
                        k: v
                        for k, v in stored.items()
                        if v["retain_until"] > now.timestamp()
                    }
                    for entry in records.values():
                        row = entry["record"]
                        if entry["deadline"] <= now.timestamp() and row["state"] in {
                            "queued",
                            "sent",
                        }:
                            row["state"] = (
                                "expired" if row["state"] == "queued" else "unknown"
                            )
                            row["completed_at"] = now.isoformat()
                    result = operation(records, now)
                    pipe.multi()  # type: ignore[no-untyped-call]
                    # Every record also has its own retention deadline.
                    expiry = max(
                        (entry["retain_until"] for entry in records.values()),
                        default=now.timestamp() + ttl,
                    )
                    pipe.set(
                        key,
                        json.dumps(records),
                        ex=max(1, math.ceil(expiry - now.timestamp())),
                    )
                    await pipe.execute()
                    return result
                except WatchError:
                    continue
        raise DomainError(
            status_code=409,
            detail="Agent command buffer busy; retry with the same command ID",
        )

    async def enqueue(
        self, agent_id: uuid.UUID, body: CommandInput, generation: str | None
    ) -> dict[str, Any]:
        fingerprint = hashlib.sha256(
            json.dumps(
                body.model_dump(mode="json", exclude={"expires_in"}), sort_keys=True
            ).encode()
        ).hexdigest()

        def operation(records: Records, now: datetime) -> dict[str, Any]:
            existing = records.get(str(body.id))
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise DomainError(status_code=409, detail="Message ID already used")
                record: dict[str, Any] = existing["record"]
                return record
            if (
                len(records) >= max(100, self.settings.AGENT_COMMS_LIMIT)
                or sum(
                    v["record"]["state"] in {"queued", "sent"} for v in records.values()
                )
                >= 100
            ):
                raise DomainError(
                    status_code=409, detail="Agent command buffer is full"
                )
            deadline = now + timedelta(seconds=body.expires_in)
            row = {
                "agent_id": str(agent_id),
                "id": str(body.id),
                "type": "command",
                "topic": body.topic,
                "device_id": str(body.device_id) if body.device_id else None,
                "payload": body.payload,
                "result": None,
                "state": "queued",
                "created_at": now.isoformat(),
                "expires_at": deadline.isoformat(),
                "completed_at": None,
            }
            records[str(body.id)] = {
                "record": row,
                "fingerprint": fingerprint,
                "generation": generation,
                "deadline": deadline.timestamp(),
                "retain_until": deadline.timestamp()
                + self.settings.AGENT_COMMS_RETENTION_SECONDS,
            }
            return row

        queued = await self.commands(agent_id, operation)
        if queued is None:
            raise DomainError(status_code=409, detail="Agent command buffer busy")
        return queued

    async def dispatch(
        self,
        agent_id: uuid.UUID,
        generation: str | None,
        allowed: Callable[[dict[str, Any]], bool],
        session_id: uuid.UUID,
    ) -> dict[str, Any] | None:
        def operation(records: Records, now: datetime) -> dict[str, Any] | None:
            for entry in records.values():
                row = entry["record"]
                if row["state"] != "queued":
                    continue
                if entry["generation"] != generation or not allowed(row):
                    row.update(state="cancelled", completed_at=now.isoformat())
                    continue
                # Claim before socket I/O; uncertain delivery is never replayed.
                row["state"] = "sent"
                return {
                    key: row[key]
                    for key in (
                        "id",
                        "type",
                        "topic",
                        "device_id",
                        "payload",
                        "expires_at",
                    )
                } | {"version": 1}
            return None

        return await self.commands(agent_id, operation, session_id)

    async def complete(
        self, agent_id: uuid.UUID, message: AgentMessage, session_id: uuid.UUID
    ) -> bool:
        def operation(records: Records, now: datetime) -> bool:
            entry = records.get(str(message.command_id))
            if not entry:
                return False
            row = entry["record"]
            if row["state"] in {"sent", "unknown"}:
                row.update(
                    state=message.status,
                    result=message.payload,
                    completed_at=now.isoformat(),
                )
                return True
            return bool(
                row["state"] == message.status and row["result"] == message.payload
            )

        return bool(await self.commands(agent_id, operation, session_id))

    async def cancel(self, agent_id: uuid.UUID) -> None:
        def operation(records: Records, now: datetime) -> None:
            for entry in records.values():
                if entry["record"]["state"] == "queued":
                    entry["record"].update(
                        state="cancelled", completed_at=now.isoformat()
                    )

        await self.commands(agent_id, operation)

    async def messages(self, agent_id: uuid.UUID, limit: int) -> list[dict[str, Any]]:
        rows = await self._eval(
            _READ,
            [
                self.key(agent_id, "lease"),
                self.key(agent_id, "records"),
                self.key(agent_id, "index"),
            ],
            time() - self.settings.AGENT_COMMS_RETENTION_SECONDS,
            limit,
        )
        received: list[dict[str, Any]] = [json.loads(row)["record"] for row in rows]
        commands = (
            await self.commands(
                agent_id,
                lambda records, _now: [entry["record"] for entry in records.values()],
            )
            or []
        )
        return sorted(
            received + commands, key=lambda row: row["created_at"], reverse=True
        )[:limit]


@asynccontextmanager
async def communication_store() -> AsyncIterator[AgentStore]:
    settings = get_settings()
    async with Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
        max_connections=10,
    ) as redis:
        yield AgentStore(redis, settings)

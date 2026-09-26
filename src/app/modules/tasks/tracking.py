"""Selectable task tracking with atomic Redis state transitions and SQL compatibility."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import WatchError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import Settings
from app.core.database.session import Database
from app.core.workers.schemas import WorkerIdentity
from app.modules.tasks.domain import ProgressPayload, TaskPayload, TaskResult, TaskStatus, task_type
from app.modules.tasks.repository import TaskRepository
from app.modules.tasks.schemas import TaskResponse


class RedisTracking:
    """Own an async Redis client; retention is fixed from record creation."""

    def __init__(self, settings: Settings) -> None:
        self.client = Redis.from_url(
            settings.task_tracking_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        self.prefix = settings.task_tracking_prefix
        self.ttl = settings.task_tracking_ttl_seconds

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[RedisTaskRepository]:
        """Each repository mutation is atomic; no lock is held during task execution."""
        yield RedisTaskRepository(self)

    async def close(self) -> None:
        await self.client.aclose()


class RedisTaskRepository:
    """Track complete task records separately from Celery's expiring result backend."""

    def __init__(self, store: RedisTracking) -> None:
        self.store = store

    def key(self, task_id: UUID | str) -> str:
        return f"{self.store.prefix}:record:{task_id}"

    def index(self, status: TaskStatus | None = None) -> str:
        return f"{self.store.prefix}:index:{status or 'all'}"

    async def get(self, task_id: UUID) -> TaskResponse | None:
        raw = await self.store.client.get(self.key(task_id))
        return TaskResponse.model_validate_json(raw) if raw else None

    async def create(self, task_id: UUID, payload: TaskPayload) -> TaskResponse:
        now = datetime.now(UTC)
        record = TaskResponse(
            id=task_id,
            celery_task_id=str(task_id),
            task_type=task_type(payload),
            status=TaskStatus.PENDING,
            created_at=now,
            updated_at=now,
            payload=payload,
            result=None,
            error=None,
            progress=0
            if isinstance(payload, ProgressPayload) and payload.report_progress
            else None,
        )
        async with self.store.client.pipeline(transaction=True) as pipe:
            pipe.set(self.key(task_id), record.model_dump_json(), ex=self.store.ttl)
            for key in (self.index(), self.index(record.status)):
                pipe.zremrangebyscore(key, "-inf", now.timestamp() - self.store.ttl)
                pipe.zadd(key, {str(task_id): now.timestamp()})
                pipe.expire(key, self.store.ttl)
            await pipe.execute()
        return record

    async def change(
        self,
        task_id: UUID,
        allowed: set[TaskStatus],
        update: Callable[[TaskResponse], dict[str, object]],
        predicate: Callable[[TaskResponse], bool] | None = None,
    ) -> bool:
        """WATCH protects claiming, cancellation and completion from concurrent writes."""
        key = self.key(task_id)
        for _ in range(20):
            async with self.store.client.pipeline(transaction=True) as pipe:
                try:
                    await pipe.watch(key)
                    raw = await pipe.get(key)
                    if not raw:
                        return False
                    record = TaskResponse.model_validate_json(raw)
                    if record.status not in allowed or (predicate and not predicate(record)):
                        return False
                    changed = record.model_copy(
                        update={
                            **update(record),
                            "updated_at": datetime.now(UTC),
                        }
                    )
                    pipe.multi()
                    pipe.set(key, changed.model_dump_json(), keepttl=True)
                    pipe.zrem(self.index(record.status), str(task_id))
                    pipe.zremrangebyscore(
                        self.index(changed.status),
                        "-inf",
                        datetime.now(UTC).timestamp() - self.store.ttl,
                    )
                    pipe.zadd(
                        self.index(changed.status), {str(task_id): record.created_at.timestamp()}
                    )
                    pipe.expire(self.index(changed.status), self.store.ttl)
                    await pipe.execute()
                    return True
                except WatchError:
                    continue
        raise RuntimeError("Concurrent task tracking updates exceeded retry limit")

    async def claim(self, task_id: UUID, worker: WorkerIdentity | None = None) -> bool:
        return await self.change(
            task_id,
            {TaskStatus.PENDING, TaskStatus.RETRY},
            lambda _: {
                "status": TaskStatus.STARTED,
                "worker_id": worker.id if worker else None,
                "worker_name": worker.name if worker else None,
            },
        )

    async def cancel(self, task_id: UUID) -> bool:
        return await self.change(
            task_id,
            {TaskStatus.PENDING, TaskStatus.STARTED, TaskStatus.RETRY},
            lambda _: {"status": TaskStatus.CANCELLED},
        )

    async def update_status(
        self,
        task_id: UUID,
        status: TaskStatus,
        *,
        result: TaskResult | None = None,
        error: str | None = None,
        expected: TaskStatus | None = None,
    ) -> bool:
        return await self.change(
            task_id,
            {expected} if expected else set(TaskStatus),
            lambda record: {
                "status": status,
                "result": result,
                "error": error,
                "progress": (
                    100
                    if status == TaskStatus.SUCCESS and record.progress is not None
                    else record.progress
                ),
            },
        )

    async def update_progress(self, task_id: UUID, progress: int) -> bool:
        """Atomically advance progress without modifying terminal records."""
        if not 0 <= progress < 100:
            raise ValueError("Running progress must be between 0 and 99")
        return await self.change(
            task_id,
            {TaskStatus.STARTED},
            lambda _: {"progress": progress},
            predicate=lambda record: record.progress is not None and record.progress <= progress,
        )

    async def list(
        self,
        *,
        limit: int,
        offset: int,
        status: TaskStatus | None = None,
    ) -> tuple[list[TaskResponse], int]:
        # Read index and records in one server-side operation. Expired records are
        # pruned by their fixed creation-time retention, keeping indexes bounded.
        script = """
        redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
        local total = redis.call('ZCARD', KEYS[1])
        local ids = redis.call('ZREVRANGE', KEYS[1], ARGV[2], ARGV[3])
        local records = {}
        for _, id in ipairs(ids) do
            local raw = redis.call('GET', ARGV[4] .. id)
            if raw then table.insert(records, raw) end
        end
        return {total, records}
        """
        total, records = await self.store.client.eval(
            script,
            1,
            self.index(status),
            datetime.now(UTC).timestamp() - self.store.ttl,
            offset,
            offset + limit - 1,
            f"{self.store.prefix}:record:",
        )
        return [TaskResponse.model_validate_json(raw) for raw in records], int(total)


def task_repository(
    session: AsyncSession | RedisTaskRepository,
) -> TaskRepository | RedisTaskRepository:
    """Keep service transaction scopes independent of the configured storage backend."""
    return TaskRepository(session) if isinstance(session, AsyncSession) else session


def create_tracking(
    settings: Settings, database: Database | None = None
) -> Database | RedisTracking:
    """Redis is the default; SQL tracking is an explicit deployment option."""
    if settings.task_tracking_backend == "redis":
        return RedisTracking(settings)
    return database if database is not None else Database(settings.database_url)

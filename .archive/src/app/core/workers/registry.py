"""Valkey worker leases with longer-lived metadata for offline visibility."""

import logging
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.config.settings import Settings
from app.core.workers.schemas import WorkerPage, WorkerState, WorkerStatus

logger = logging.getLogger(__name__)


class RegistryUnavailableError(RuntimeError):
    """The presence store is unavailable; do not misreport workers as offline."""


def record_key(prefix: str, worker_id: UUID | str) -> str:
    """Namespace retained metadata separately from its expiring liveness lease."""
    return f"{prefix}:record:{worker_id}"


def lease_key(prefix: str, worker_id: UUID | str) -> str:
    """Return the authoritative short-lived presence key."""
    return f"{prefix}:lease:{worker_id}"


class WorkerPublisher:
    """Publish worker presence synchronously from its heartbeat thread.

    Args:
        settings: Registry URL, key prefix, lease TTL and metadata retention.

    Usage:
        Call publish(status) for heartbeats and offline transitions, then close()
        in the owning thread. Redis errors propagate to the supervisor.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client: Redis = Redis.from_url(
            settings.worker_registry_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
            retry=Retry(NoBackoff(), 0),
        )

    def publish(self, status: WorkerStatus) -> None:
        """Atomically refresh metadata and lease, or explicitly remove an offline lease."""
        prefix = self.settings.worker_registry_prefix
        with self.client.pipeline(transaction=True) as pipeline:
            pipeline.set(
                record_key(prefix, status.id),
                status.model_dump_json(),
                ex=self.settings.worker_retention_seconds,
            )
            if status.state == WorkerState.OFFLINE:
                pipeline.delete(lease_key(prefix, status.id))
            else:
                pipeline.set(lease_key(prefix, status.id), "1", ex=self.settings.worker_ttl_seconds)
            pipeline.zadd(f"{prefix}:index", {str(status.id): status.last_seen.timestamp()})
            pipeline.zremrangebyscore(
                f"{prefix}:index",
                "-inf",
                status.last_seen.timestamp() - self.settings.worker_retention_seconds,
            )
            pipeline.execute()

    def close(self) -> None:
        """Close connections inside the heartbeat thread that owns them."""
        self.client.close()


class WorkerRegistry:
    """Read worker presence asynchronously, independently of task history.

    Args:
        settings: Registry connection, retention and enabled-state configuration.

    Usage:
        Share within the API lifespan, await list() for presence snapshots and
        await close() during shutdown.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = AsyncRedis.from_url(
            settings.worker_registry_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
            retry=Retry(NoBackoff(), 0),
        )

    async def list(self, limit: int = 100, *, active_only: bool = True) -> WorkerPage:
        """Read workers in descending order of their indexed last-seen time.

        Args:
            limit: Maximum number of workers to return; callers supply a positive value.
            active_only: Exclude expired leases and non-idle/non-busy states when True.

        Returns:
            WorkerPage with matching workers, or an empty page when disabled.
            Retained inactive records are reported as offline with zero active tasks.

        Raises:
            RegistryUnavailableError: Valkey cannot be read; this is not an empty registry.
        """
        if not self.settings.worker_registry_enabled:
            return WorkerPage(items=[], limit=limit)
        prefix = self.settings.worker_registry_prefix
        cutoff = datetime.now(UTC).timestamp() - self.settings.worker_retention_seconds
        workers: list[WorkerStatus] = []
        seen: set[UUID] = set()
        offset = 0
        batch_size = max(100, limit)
        try:
            while len(workers) < limit:
                identifiers = await self.client.zrevrangebyscore(
                    f"{prefix}:index",
                    "+inf",
                    cutoff,
                    start=offset,
                    num=batch_size,
                )
                if not identifiers:
                    break
                offset += len(identifiers)
                keys = [
                    key
                    for identifier in identifiers
                    for key in (record_key(prefix, identifier), lease_key(prefix, identifier))
                ]
                values = await self.client.mget(keys)
                for position in range(0, len(values), 2):
                    if values[position] is None:
                        continue
                    try:
                        status = WorkerStatus.model_validate_json(values[position])
                    except ValidationError:
                        logger.warning("invalid_worker_registration")
                        continue
                    active = values[position + 1] is not None and status.state in {
                        WorkerState.IDLE,
                        WorkerState.BUSY,
                    }
                    if not active:
                        if active_only:
                            continue
                        status = status.model_copy(
                            update={
                                "state": WorkerState.OFFLINE,
                                "active_tasks": 0,
                            }
                        )
                    if status.id in seen:
                        continue
                    seen.add(status.id)
                    workers.append(status)
                    if len(workers) == limit:
                        break
                if len(identifiers) < batch_size:
                    break
        except RedisError as error:
            raise RegistryUnavailableError("Worker registry unavailable") from error
        return WorkerPage(items=workers, limit=limit)

    async def close(self) -> None:
        """Release API-side sockets at lifespan shutdown."""
        await self.client.aclose()

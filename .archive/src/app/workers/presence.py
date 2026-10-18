"""Worker-owned heartbeat lifecycle independent of long-running prefork tasks."""

import logging
import threading
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from celery import Celery, bootsteps
from redis.exceptions import RedisError

from app.config.settings import Settings
from app.core.workers.history import WorkerArchive
from app.core.workers.registry import WorkerPublisher
from app.core.workers.schemas import WorkerState, WorkerStatus

logger = logging.getLogger(__name__)


class WorkerTaskState(Protocol):
    """Read-only portion of Celery's supervisor task state."""

    active_requests: Collection[object]


class WorkerController(Protocol):
    """The Celery controller attributes required by the presence lifecycle."""

    app: Celery
    hostname: str
    concurrency: int
    state: WorkerTaskState


class WorkerPresence(bootsteps.StartStopStep):  # type: ignore[misc]
    """Start heartbeat I/O only after Celery's pool has been initialized."""

    requires = ("celery.worker.components:Pool",)

    def start(self, worker: WorkerController) -> None:
        """Own one thread and one registry client per supervisor, never per pool child."""
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(worker,), name="worker-presence", daemon=True
        )
        self._thread.start()

    def _run(self, worker: WorkerController) -> None:
        settings = Settings.model_validate(worker.app.conf.worker_presence_settings)
        publisher = WorkerPublisher(settings)
        archive = WorkerArchive(settings.database_url) if settings.worker_metadata_persist else None
        started = datetime.now(UTC)
        status = WorkerStatus(
            id=UUID(worker.app.conf.worker_instance_id),
            name=worker.hostname,
            state=WorkerState.IDLE,
            started_at=started,
            last_seen=started,
            concurrency=worker.concurrency,
            modules=tuple(worker.app.conf.loaded_modules),
            queues=settings.worker_queues,
            execution_context=settings.worker_context,
            metadata=settings.worker_metadata,
            heartbeat_seconds=settings.worker_heartbeat_seconds,
            lease_ttl_seconds=settings.worker_ttl_seconds,
            task_types=tuple(
                sorted(name for name in worker.app.tasks if not name.startswith("celery."))
            ),
        )
        try:
            while not self._stop.is_set():
                active = len(worker.state.active_requests)
                status = status.model_copy(
                    update={
                        "state": WorkerState.BUSY if active else WorkerState.IDLE,
                        "active_tasks": active,
                        "last_seen": datetime.now(UTC),
                    }
                )
                try:
                    publisher.publish(status)
                except RedisError:
                    logger.warning("worker_heartbeat_unavailable")
                if archive:
                    archive.submit(status)
                self._stop.wait(settings.worker_heartbeat_seconds)
        finally:
            status = status.model_copy(
                update={
                    "state": WorkerState.OFFLINE,
                    "active_tasks": 0,
                    "last_seen": datetime.now(UTC),
                }
            )
            if archive:
                archive.submit(status)
            try:
                publisher.publish(status)
            except RedisError:
                logger.warning("worker_shutdown_registration_unavailable")
            finally:
                publisher.close()
                if archive:
                    archive.close()

    def stop(self, worker: WorkerController) -> None:
        """Stop heartbeats and publish offline state on graceful shutdown."""
        self._stop.set()
        self._thread.join(timeout=5)
        if self._thread.is_alive():
            logger.warning("worker_heartbeat_shutdown_timeout")

    def terminate(self, worker: WorkerController) -> None:
        """Use the same bounded cleanup for Celery's cold shutdown."""
        self.stop(worker)

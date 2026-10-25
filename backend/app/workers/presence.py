"""One heartbeat thread per worker supervisor, started after pool creation."""

import logging
import threading
from time import time
from typing import Any

from celery import bootsteps
from redis.exceptions import RedisError

from app.modules.workers import store
from app.workers.config import get_settings

logger = logging.getLogger(__name__)


class WorkerPresence(bootsteps.StartStopStep):
    requires = ("celery.worker.components:Pool",)

    def start(self, parent: Any) -> None:
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(parent,), daemon=True, name="worker-presence"
        )
        self._thread.start()

    def _run(self, worker: Any) -> None:
        settings = get_settings()
        record = {
            "id": worker.app.conf.monitoring_worker_id,
            "name": worker.hostname,
            "state": "idle",
            "started_at": time(),
            "last_seen": time(),
            "concurrency": worker.concurrency,
            "active_tasks": 0,
            "processed": 0,
            "queues": sorted(worker.app.amqp.queues.consume_from),
            "task_types": sorted(
                name for name in worker.app.tasks if not name.startswith("celery.")
            ),
        }
        try:
            while not self._stop.is_set():
                try:
                    active = list(worker.state.active_requests)
                except RuntimeError:
                    # Celery mutates its weak request set on the supervisor thread.
                    self._stop.wait(settings.WORKER_HEARTBEAT_SECONDS)
                    continue
                record.update(
                    last_seen=time(),
                    active_tasks=len(active),
                    state="busy" if active else "idle",
                    processed=sum(worker.state.total_count.values()),
                )
                try:
                    store.publish_worker(record)
                except RedisError:
                    logger.warning("Worker heartbeat unavailable")
                # Recover current work after a temporary monitoring-store outage.
                for request in active:
                    if getattr(
                        worker.app.tasks.get(request.name), "monitoring_disabled", False
                    ):
                        continue
                    store.task_change(
                        request.id,
                        request.name,
                        "active",
                        worker_id=record["id"],
                        worker_name=record["name"],
                        attempt=request.request_dict.get("retries", 0),
                    )
                self._stop.wait(settings.WORKER_HEARTBEAT_SECONDS)
        finally:
            record.update(state="offline", last_seen=time(), active_tasks=0)
            try:
                store.publish_worker(record)
            except RedisError:
                logger.warning("Worker offline notification unavailable")

    def stop(self, parent: Any) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        if self._thread.is_alive():
            logger.warning("Worker presence shutdown timed out; lease will expire")

    def terminate(self, parent: Any) -> None:
        self.stop(parent)

"""Central Celery-event receiver: python -m app.workers.event_monitor.

Run one instance per application/broker namespace. Redis remains the expiring
monitoring store; domain-managed tasks retain their own status authority.
Arguments, results, exception text and tracebacks are never persisted here.
"""

import logging
import math
import signal
from types import FrameType
from typing import Any

from celery import Celery
from kombu.mixins import ConsumerMixin
from redis.exceptions import RedisError

from app.modules.workers import store

logger = logging.getLogger(__name__)
STATES = {
    "task-sent": "queued",
    "task-received": "reserved",
    "task-started": "active",
    "task-succeeded": "succeeded",
    "task-failed": "failed",
    "task-retried": "retrying",
    "task-revoked": "cancelled",
}


def timestamp(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number) and number > 0:
            return number
    return None


class EventAdapter:
    def __init__(self, application: Celery) -> None:
        self.application = application

    def receive(self, event: dict[str, Any]) -> None:
        """Translate a strict allowlist; never write domain database state."""
        try:
            if event.get("type") in STATES:
                self.task(event)
            elif event.get("type") in {"worker-heartbeat", "worker-offline"}:
                self.worker(event)
        except RedisError, TypeError, ValueError:
            logger.warning("Celery event monitoring unavailable or invalid event")

    def task(self, event: dict[str, Any]) -> None:
        task_id = event.get("uuid")
        observed = timestamp(event.get("timestamp"))
        if (
            not isinstance(task_id, str)
            or not 0 < len(task_id) <= 255
            or observed is None
        ):
            return
        current = store.read_task(task_id)
        name = event.get("name") or (current or {}).get("name")
        if not isinstance(name, str) or name.startswith("celery."):
            return
        task = self.application.tasks.get(name)
        if (
            task is None
            or getattr(task, "monitoring_managed", False)
            or getattr(task, "monitoring_disabled", False)
        ):
            return
        if current:
            if current.get("state") in store.TERMINAL:
                return
            # Local signal/progress updates take precedence over delayed events.
            if observed < current.get("updated_at", 0):
                return
        state = STATES[event["type"]]
        if (
            current
            and current.get("state") == "active"
            and state in {"queued", "reserved"}
        ):
            return
        fields: dict[str, Any] = {}
        hostname = event.get("hostname")
        if (
            event["type"] != "task-sent"
            and isinstance(hostname, str)
            and len(hostname) <= 255
        ):
            fields["worker_name"] = hostname
            worker = next(
                (item for item in store.read_workers() if item["name"] == hostname),
                None,
            )
            if worker:
                fields["worker_id"] = worker["id"]
        retries = event.get("retries")
        if isinstance(retries, int) and not isinstance(retries, bool) and retries >= 0:
            fields["attempt"] = retries
        if state == "active":
            fields["started_at"] = observed
        if state == "failed":
            fields["error"] = "Task failed. Check worker logs."
        elif state == "retrying":
            fields["error"] = "Task will be retried. Check worker logs."
        store.task_change(task_id, name, state, **fields)

    def worker(self, event: dict[str, Any]) -> None:
        hostname = event.get("hostname")
        observed = timestamp(event.get("timestamp"))
        if not isinstance(hostname, str) or observed is None:
            return
        # Existing presence records supply identity, queues and registered tasks.
        # Native events must not fabricate a second record for the same worker.
        for worker in store.read_workers():
            if worker["name"] != hostname or observed < worker["last_seen"]:
                continue
            if event["type"] == "worker-offline":
                worker.update(state="offline", active_tasks=0)
            else:
                active = event.get("active")
                if (
                    not isinstance(active, int)
                    or isinstance(active, bool)
                    or active < 0
                ):
                    return
                worker.update(state="busy" if active else "idle", active_tasks=active)
            worker["last_seen"] = observed
            store.publish_worker(worker)


class EventMonitor(ConsumerMixin):
    """Kombu reconnects the receiver after broker outages."""

    def __init__(self, application: Celery) -> None:
        self.connection = application.connection_for_read()
        try:
            self.receiver = application.events.Receiver(
                self.connection, handlers={"*": EventAdapter(application).receive}
            )
        except BaseException:
            # Receiver construction can connect before the consume loop starts.
            self.connection.release()
            raise

    def get_consumers(self, Consumer, channel):
        return self.receiver.get_consumers(Consumer, channel)

    def on_connection_error(self, exc, interval):
        # Broker URLs and exception messages may contain credentials.
        logger.warning("Celery event connection lost; retrying in %s seconds", interval)


def main() -> None:
    from app.core.logging import setup_logging
    from app.workers.celery_app import celery_app

    setup_logging()
    monitor: EventMonitor | None = None

    def stop(_signum: int, _frame: FrameType | None) -> None:
        # Interrupt socket waits and Kombu retries, unwinding connection contexts.
        # Further stop signals must not interrupt connection cleanup.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        monitor = EventMonitor(celery_app)
        monitor.run()
    finally:
        if monitor is not None:
            monitor.connection.release()


if __name__ == "__main__":
    main()

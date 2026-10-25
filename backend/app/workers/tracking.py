"""Celery adapters for payload-free task monitoring and worker identity."""

from time import time
from typing import Any
from uuid import uuid4

from celery import Celery, signals

from app.modules.workers import store
from app.workers.presence import WorkerPresence


def register_tracking(application: Celery) -> None:
    """Connect process-local signals without opening sockets at import time."""

    def tracking_enabled(name: str) -> bool:
        return not getattr(application.tasks.get(name), "monitoring_disabled", False)

    def worker_init(sender: Any, **_: Any) -> None:
        if sender.app is application:
            application.conf.monitoring_worker_id = uuid4().hex
            application.conf.monitoring_worker_name = sender.hostname

    def published(sender: str, headers: dict[str, Any], **_: Any) -> None:
        if (
            sender in application.tasks
            and not sender.startswith("celery.")
            and tracking_enabled(sender)
        ):
            store.task_change(
                headers["id"],
                sender,
                "queued",
                eta=headers.get("eta"),
                attempt=headers.get("retries", 0),
            )

    def received(sender: Any, request: Any, **_: Any) -> None:
        if sender.app is application and tracking_enabled(request.name):
            store.task_change(
                request.id,
                request.name,
                "scheduled" if request.eta else "reserved",
                worker_id=application.conf.monitoring_worker_id,
                worker_name=application.conf.monitoring_worker_name,
                eta=request.eta.isoformat() if request.eta else None,
                attempt=request.request_dict.get("retries", 0),
            )

    def started(sender: Any, task_id: str, **_: Any) -> None:
        if sender.app is application and tracking_enabled(sender.name):
            store.task_change(
                task_id,
                sender.name,
                "active",
                started_at=time(),
                worker_id=application.conf.get("monitoring_worker_id"),
                worker_name=sender.request.hostname,
                attempt=sender.request.retries,
            )

    def finished(sender: Any, task_id: str, state: str, **_: Any) -> None:
        if (
            not tracking_enabled(sender.name)
            or sender.app is not application
            or getattr(sender, "monitoring_managed", False)
        ):
            return
        states = {
            "SUCCESS": "succeeded",
            "FAILURE": "failed",
            "RETRY": "retrying",
            "REVOKED": "cancelled",
        }
        if state in states:
            store.task_change(
                task_id, sender.name, states[state], attempt=sender.request.retries
            )

    def failed(sender: Any, task_id: str, **_: Any) -> None:
        # Also runs in the supervisor for a lost child process, where postrun
        # cannot fire. This records telemetry, never unlocks domain work.
        if sender.app is application and tracking_enabled(sender.name):
            store.task_change(task_id, sender.name, "failed")

    def revoked(sender: Any, request: Any, **_: Any) -> None:
        if sender.app is application and tracking_enabled(request.name):
            store.task_change(request.id, request.name, "cancelled")

    for signal, handler in (
        (signals.worker_init, worker_init),
        (signals.after_task_publish, published),
        (signals.task_received, received),
        (signals.task_prerun, started),
        (signals.task_postrun, finished),
        (signals.task_failure, failed),
        (signals.task_revoked, revoked),
    ):
        signal.connect(handler, weak=False)
    assert application.steps is not None
    application.steps["worker"].add(WorkerPresence)

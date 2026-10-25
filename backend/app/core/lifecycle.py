"""Lifecycle contracts shared by API and worker processes."""

import os
from typing import Literal

from pydantic import BaseModel

from app.core.event_bus import EventBus


class LifecycleData(BaseModel):
    application: Literal["fastapi", "celery"]
    process: Literal["api", "worker", "pool"]
    pid: int


def register_lifecycle_events(bus: EventBus) -> None:
    bus.register("app.started", LifecycleData)
    bus.register("app.stopping", LifecycleData)


async def emit_lifecycle(
    bus: EventBus,
    event: str,
    application: Literal["fastapi", "celery"],
    callerobject: object,
    process: Literal["api", "worker", "pool"] = "api",
) -> None:
    # Cleanup listeners must not prevent later listeners from running.
    await bus.emit(
        event,
        LifecycleData(application=application, process=process, pid=os.getpid()),
        caller=application,
        callerobject=callerobject,
        continue_on_error=True,
    )

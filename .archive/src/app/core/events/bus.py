"""Typed in-process events; separate transport connects API and worker processes."""

from collections.abc import Awaitable, Callable
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.tasks.domain import TaskStatus


class EventName(StrEnum):
    """Stable, versionable application event names."""

    TASK_CHANGED = "task.changed"


class TaskChanged(BaseModel):
    """Persisted state notification; database remains authoritative."""

    name: EventName = EventName.TASK_CHANGED
    task_id: UUID
    status: TaskStatus
    progress: int | None = Field(default=None, ge=0, le=100)


class EventBus:
    """Dispatch task notifications sequentially within one process.

    Usage:
        Subscribe async handlers during application assembly, then await publish().
        Use a transport bridge for delivery between processes; this bus neither
        persists nor replays events.
    """

    def __init__(self) -> None:
        self._handlers: list[Callable[[TaskChanged], Awaitable[None]]] = []

    def subscribe(self, handler: Callable[[TaskChanged], Awaitable[None]]) -> None:
        """Register an async handler unless it is already subscribed.

        Args:
            handler: Callable accepting TaskChanged and returning an awaitable.
                Registrations last for the lifetime of this bus.
        """
        if handler not in self._handlers:
            self._handlers.append(handler)

    async def publish(self, event: TaskChanged) -> None:
        """Await a snapshot of subscribers in registration order.

        Args:
            event: Notification of persisted task state.

        Raises:
            Exception: A subscriber failure propagates and stops delivery to the
                remaining subscribers for this publication.
        """
        for handler in tuple(self._handlers):
            await handler(event)

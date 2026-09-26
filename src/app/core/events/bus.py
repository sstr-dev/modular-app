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
    """Dispatch sequentially with explicit subscriptions and visible handler failures."""

    def __init__(self) -> None:
        self._handlers: list[Callable[[TaskChanged], Awaitable[None]]] = []

    def subscribe(self, handler: Callable[[TaskChanged], Awaitable[None]]) -> None:
        """Register once during application assembly."""
        if handler not in self._handlers:
            self._handlers.append(handler)

    async def publish(self, event: TaskChanged) -> None:
        """Await each subscriber; exceptions propagate to the publishing boundary."""
        for handler in tuple(self._handlers):
            await handler(event)

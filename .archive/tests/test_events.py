"""Verify explicit event subscriptions and observable handler failures."""

from uuid import uuid4

import pytest

from app.core.events.bus import EventBus, TaskChanged
from app.modules.tasks.domain import TaskStatus


async def test_subscription_receives_typed_event_once() -> None:
    bus = EventBus()
    received: list[TaskChanged] = []

    async def handler(event: TaskChanged) -> None:
        received.append(event)

    bus.subscribe(handler)
    bus.subscribe(handler)
    event = TaskChanged(task_id=uuid4(), status=TaskStatus.STARTED)
    await bus.publish(event)
    assert received == [event]


async def test_handler_errors_are_not_silently_swallowed() -> None:
    async def failing_handler(event: TaskChanged) -> None:
        raise ValueError("subscriber failed")

    bus = EventBus()
    bus.subscribe(failing_handler)
    with pytest.raises(ValueError, match="subscriber failed"):
        await bus.publish(TaskChanged(task_id=uuid4(), status=TaskStatus.SUCCESS))

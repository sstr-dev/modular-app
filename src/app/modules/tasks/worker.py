"""Thin Celery adapter and per-execution resource composition for the task module."""

import asyncio
from typing import Protocol
from uuid import UUID

from celery import Celery
from pydantic import JsonValue

from app.config.settings import Settings
from app.core.events.bus import EventBus
from app.core.events.transport import ValkeyEvents
from app.core.workers.schemas import WorkerIdentity
from app.modules.tasks.domain import (
    AddPayload,
    ExamplePayload,
    ProgressPayload,
    ReversePayload,
    TaskType,
)
from app.modules.tasks.execution import TaskExecutor
from app.modules.tasks.tracking import create_tracking


async def execute_task(
    settings: Settings,
    task_id: str,
    payload: dict[str, JsonValue],
    worker: WorkerIdentity,
    kind: TaskType = TaskType.EXAMPLE,
) -> dict[str, JsonValue]:
    """Create and dispose worker resources within one task's private async loop."""
    database = create_tracking(settings)
    events = ValkeyEvents(settings.events_url) if settings.events_enabled else None
    try:
        result = await TaskExecutor(database, events or EventBus()).execute(
            UUID(task_id),
            (
                ReversePayload.model_validate(payload)
                if kind == TaskType.REVERSE
                else ProgressPayload.model_validate(payload)
                if kind == TaskType.PROGRESS
                else AddPayload.model_validate(payload)
                if kind == TaskType.ADD
                else ExamplePayload.model_validate(payload)
            ),
            worker=worker,
        )
        return result.model_dump() if result else {}
    finally:
        await database.close()
        if events:
            await events.close()


class TaskRequest(Protocol):
    """The subset of Celery request metadata needed for durable worker attribution."""

    hostname: str


class BoundTask(Protocol):
    """Typed boundary around Celery's untyped bound task instance."""

    request: TaskRequest
    app: Celery


def register_worker(application: Celery, settings: Settings) -> None:
    """Register the stable task name on this worker's explicit Celery application."""

    def example(
        self: BoundTask, task_id: str, payload: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        worker = WorkerIdentity(
            id=UUID(self.app.conf.worker_instance_id), name=self.request.hostname
        )
        return asyncio.run(execute_task(settings, task_id, payload, worker))

    def add(self: BoundTask, task_id: str, payload: dict[str, JsonValue]) -> dict[str, JsonValue]:
        worker = WorkerIdentity(
            id=UUID(self.app.conf.worker_instance_id), name=self.request.hostname
        )
        return asyncio.run(execute_task(settings, task_id, payload, worker, TaskType.ADD))

    def progress(
        self: BoundTask, task_id: str, payload: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        worker = WorkerIdentity(
            id=UUID(self.app.conf.worker_instance_id), name=self.request.hostname
        )
        return asyncio.run(execute_task(settings, task_id, payload, worker, TaskType.PROGRESS))

    def reverse(
        self: BoundTask, task_id: str, payload: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        worker = WorkerIdentity(
            id=UUID(self.app.conf.worker_instance_id), name=self.request.hostname
        )
        return asyncio.run(execute_task(settings, task_id, payload, worker, TaskType.REVERSE))

    application.task(name=TaskType.EXAMPLE.value, shared=False, bind=True)(example)
    application.task(name=TaskType.ADD.value, shared=False, bind=True)(add)
    application.task(name=TaskType.PROGRESS.value, shared=False, bind=True)(progress)
    application.task(name=TaskType.REVERSE.value, shared=False, bind=True)(reverse)

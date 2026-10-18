"""Worker-side application behavior without Celery framework dependencies."""

import asyncio
import logging
from uuid import UUID

from app.core.database.session import Database
from app.core.events.bus import TaskChanged
from app.core.events.transport import EventPublisher
from app.core.workers.schemas import WorkerIdentity
from app.modules.tasks.domain import (
    AddPayload,
    AddResult,
    ExamplePayload,
    ExampleResult,
    ProgressPayload,
    ProgressResult,
    ReversePayload,
    TaskPayload,
    TaskResult,
    TaskStatus,
)
from app.modules.tasks.tracking import RedisTracking, task_repository

logger = logging.getLogger(__name__)


def transform_message(payload: ExamplePayload) -> ExampleResult:
    """Perform the small deterministic example operation."""
    return ExampleResult(message=payload.message.upper())


class TaskExecutor:
    """Own short state transitions around domain work; never hold a DB lock during work."""

    def __init__(self, database: Database | RedisTracking, events: EventPublisher) -> None:
        self.database = database
        self.events = events

    async def report_progress(self, task_id: UUID, completed: int, total: int) -> bool:
        """Publish committed percentages; return false when the task is no longer running."""
        if total <= 0 or not 0 <= completed <= total:
            raise ValueError("Invalid completed/total progress")
        progress = min(99, completed * 100 // total)
        async with self.database.transaction() as session:
            changed = await task_repository(session).update_progress(task_id, progress)
        if changed:
            await self.events.publish(
                TaskChanged(
                    task_id=task_id,
                    status=TaskStatus.STARTED,
                    progress=progress,
                )
            )
        return changed

    async def run_progress(self, task_id: UUID, payload: ProgressPayload) -> ProgressResult | None:
        """Sum squares one batch at a time, checking cancellation between batches."""
        total = 0
        for step in range(1, payload.steps + 1):
            await asyncio.sleep(payload.delay_seconds)
            async with self.database.transaction() as session:
                record = await task_repository(session).get(task_id)
            if record is None or record.status != TaskStatus.STARTED:
                return None
            total += step * step
            if payload.report_progress and not await self.report_progress(
                task_id, step, payload.steps
            ):
                return None
        return ProgressResult(completed_steps=payload.steps, sum_squares=total)

    async def execute(
        self, task_id: UUID, payload: TaskPayload, *, worker: WorkerIdentity | None = None
    ) -> TaskResult | None:
        """Claim once and retain sanitized failures without exposing internal exceptions."""
        async with self.database.transaction() as session:
            claimed = await task_repository(session).claim(task_id, worker)
        if not claimed:
            logger.info("task_not_claimed", extra={"task_id": str(task_id)})
            return None
        await self.events.publish(TaskChanged(task_id=task_id, status=TaskStatus.STARTED))
        result: TaskResult | None
        try:
            for _ in range(payload.duration_seconds if isinstance(payload, ExamplePayload) else 0):
                await asyncio.sleep(1)
                async with self.database.transaction() as session:
                    record = await task_repository(session).get(task_id)
                    if record is None or record.status == TaskStatus.CANCELLED:
                        return None
            if isinstance(payload, ProgressPayload):
                result = await self.run_progress(task_id, payload)
                if result is None:
                    return None
            elif isinstance(payload, ReversePayload):
                result = ExampleResult(message=payload.text[::-1])
            elif isinstance(payload, AddPayload):
                result = AddResult(sum=payload.a + payload.b)
            else:
                result = transform_message(payload)
        except Exception:
            async with self.database.transaction() as session:
                changed = await task_repository(session).update_status(
                    task_id,
                    TaskStatus.FAILURE,
                    error="Task execution failed",
                    expected=TaskStatus.STARTED,
                )
            if changed:
                await self.events.publish(TaskChanged(task_id=task_id, status=TaskStatus.FAILURE))
            logger.exception("task_execution_failed", extra={"task_id": str(task_id)})
            raise
        async with self.database.transaction() as session:
            changed = await task_repository(session).update_status(
                task_id, TaskStatus.SUCCESS, result=result, expected=TaskStatus.STARTED
            )
        if changed:
            await self.events.publish(
                TaskChanged(
                    task_id=task_id,
                    status=TaskStatus.SUCCESS,
                    progress=100
                    if isinstance(payload, ProgressPayload) and payload.report_progress
                    else None,
                )
            )
            return result
        return None

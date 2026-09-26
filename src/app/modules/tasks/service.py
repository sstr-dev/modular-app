"""Task use cases backed by the configured Redis or SQL tracking store."""

from uuid import UUID, uuid4

from app.core.database.session import Database
from app.core.events.bus import TaskChanged
from app.core.events.transport import EventPublisher
from app.modules.tasks.domain import (
    DispatchError,
    TaskConflictError,
    TaskDispatcher,
    TaskNotFoundError,
    TaskPayload,
    TaskStatus,
)
from app.modules.tasks.schemas import TaskPage, TaskResponse
from app.modules.tasks.tracking import RedisTracking, task_repository


class TaskService:
    """Persist before publishing so fast workers always see their task record."""

    def __init__(
        self,
        database: Database | RedisTracking,
        dispatcher: TaskDispatcher,
        events: EventPublisher | None = None,
    ) -> None:
        self.database = database
        self.dispatcher = dispatcher
        self.events = events

    async def create(self, payload: TaskPayload) -> TaskResponse:
        """Commit the ID, enqueue outside the transaction, and expose current state."""
        task_id = uuid4()
        async with self.database.transaction() as session:
            await task_repository(session).create(task_id, payload)
        try:
            await self.dispatcher.dispatch(task_id, payload)
        except DispatchError:
            async with self.database.transaction() as session:
                await task_repository(session).update_status(
                    task_id,
                    TaskStatus.FAILURE,
                    error="Broker dispatch was not confirmed",
                    expected=TaskStatus.PENDING,
                )
            raise
        record = await self.get(task_id)
        if record is None:
            raise RuntimeError("Committed task record disappeared")
        return record

    async def get(self, task_id: UUID) -> TaskResponse | None:
        """Read tracked state; do not infer existence from Celery's PENDING result."""
        async with self.database.transaction() as session:
            record = await task_repository(session).get(task_id)
            return TaskResponse.model_validate(record) if record else None

    async def list(
        self, *, limit: int = 20, offset: int = 0, status: TaskStatus | None = None
    ) -> TaskPage:
        """Read a bounded task history for HTTP clients and the frontend manager."""
        async with self.database.transaction() as session:
            records, total = await task_repository(session).list(
                limit=limit, offset=offset, status=status
            )
            return TaskPage(
                items=[TaskResponse.model_validate(record) for record in records],
                total=total,
                limit=limit,
                offset=offset,
            )

    async def cancel(self, task_id: UUID) -> TaskResponse:
        """Persist cooperative cancellation; never terminate a worker process."""
        async with self.database.transaction() as session:
            changed = await task_repository(session).cancel(task_id)
        record = await self.get(task_id)
        if record is None:
            raise TaskNotFoundError(task_id)
        if not changed and record.status != TaskStatus.CANCELLED:
            raise TaskConflictError("Only queued or running tasks can be cancelled")
        if changed and self.events:
            await self.events.publish(TaskChanged(task_id=task_id, status=TaskStatus.CANCELLED))
        return record

    async def retry(self, task_id: UUID) -> TaskResponse:
        """Create a new attempt with retained input, preserving the original task history."""
        record = await self.get(task_id)
        if record is None:
            raise TaskNotFoundError(task_id)
        if not record.can_retry or record.payload is None:
            raise TaskConflictError(
                "Only failed or cancelled tasks with retained input can be retried"
            )
        return await self.create(record.payload)

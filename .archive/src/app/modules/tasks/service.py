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
    """Submit and control tracked tasks without owning the injected resources.

    Args:
        database: Configured SQL or Redis tracking store.
        dispatcher: Adapter that submits persisted task IDs and payloads to workers.
        events: Optional publisher for cancellation notifications.

    Usage:
        Use container.tasks in API adapters or task_service_scope(settings) in
        standalone callers. Await create(), get(), list(), cancel() or retry().
    """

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
        """Persist a new task before dispatching it outside the transaction.

        Args:
            payload: Validated task input passed to the configured dispatcher.

        Returns:
            Current tracked state, which may already reflect worker progress.

        Raises:
            DispatchError: Dispatch was not confirmed; a still-pending task is marked failed.
            RuntimeError: The committed task record disappeared before it could be read.
        """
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
        """Return tracked state for task_id, or None when absent.

        The tracking store is authoritative; Celery's PENDING result does not prove
        that a task exists.
        """
        async with self.database.transaction() as session:
            record = await task_repository(session).get(task_id)
            return TaskResponse.model_validate(record) if record else None

    async def list(
        self, *, limit: int = 20, offset: int = 0, status: TaskStatus | None = None
    ) -> TaskPage:
        """Read a page of tracked task history.

        Args:
            limit: Maximum records to return.
            offset: Number of matching records to skip.
            status: Optional exact status filter.

        Returns:
            TaskPage containing records, matching total and pagination parameters.
        """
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
        """Persist cooperative cancellation without terminating a worker process.

        Args:
            task_id: Queued or running task to cancel; already-cancelled tasks are accepted.

        Returns:
            Tracked task state read after the cancellation attempt.

        Raises:
            TaskNotFoundError: The task does not exist.
            TaskConflictError: Its current state does not allow cancellation.
        """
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
        """Submit a new attempt while preserving the original task history.

        Args:
            task_id: Failed or cancelled task whose input is still retained.

        Returns:
            Newly created task with a new ID and the original payload.

        Raises:
            TaskNotFoundError: The original task does not exist.
            TaskConflictError: The original task cannot be retried or its input has expired.
            DispatchError: Dispatch of the new attempt was not confirmed.
        """
        record = await self.get(task_id)
        if record is None:
            raise TaskNotFoundError(task_id)
        if not record.can_retry or record.payload is None:
            raise TaskConflictError(
                "Only failed or cancelled tasks with retained input can be retried"
            )
        return await self.create(record.payload)

"""Persistence operations; the caller owns transaction boundaries."""

from uuid import UUID

from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.workers.schemas import WorkerIdentity
from app.modules.tasks.domain import ProgressPayload, TaskPayload, TaskResult, TaskStatus, task_type
from app.modules.tasks.models import TaskRecord, utc_now


class TaskRepository:
    """Use one injected session, never shared across requests or processes."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, task_id: UUID) -> TaskRecord | None:
        """Return the application record or None for an unknown identifier."""
        return await self.session.get(TaskRecord, task_id)

    async def create(self, task_id: UUID, payload: TaskPayload | None = None) -> TaskRecord:
        """Stage a pending record with a preassigned Celery ID."""
        record = TaskRecord(
            id=task_id,
            celery_task_id=str(task_id),
            task_type=task_type(payload) if payload is not None else "app.tasks.example",
            status=TaskStatus.PENDING,
            progress=0
            if isinstance(payload, ProgressPayload) and payload.report_progress
            else None,
            payload=payload.model_dump(mode="json") if payload is not None else None,
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def claim(self, task_id: UUID, worker: WorkerIdentity | None = None) -> bool:
        """Atomically claim a pending job, preventing duplicate example execution."""
        statement = (
            update(TaskRecord)
            .where(
                TaskRecord.id == task_id,
                TaskRecord.status.in_([TaskStatus.PENDING, TaskStatus.RETRY]),
            )
            .values(
                status=TaskStatus.STARTED,
                updated_at=utc_now(),
                worker_id=worker.id if worker else None,
                worker_name=worker.name if worker else None,
            )
            .returning(TaskRecord.id)
        )
        return (await self.session.execute(statement)).scalar_one_or_none() is not None

    async def update_status(
        self,
        task_id: UUID,
        status: TaskStatus,
        *,
        result: TaskResult | None = None,
        error: str | None = None,
        expected: TaskStatus | None = None,
    ) -> bool:
        """Update state, optionally guarded against a concurrent worker transition."""
        statement = update(TaskRecord).where(TaskRecord.id == task_id)
        if expected is not None:
            statement = statement.where(TaskRecord.status == expected)
        result_row = await self.session.execute(
            statement.values(
                status=status,
                progress=(
                    case((TaskRecord.progress.is_not(None), 100), else_=None)
                    if status == TaskStatus.SUCCESS
                    else TaskRecord.progress
                ),
                result=result.model_dump() if result else None,
                error=error,
                updated_at=utc_now(),
            ).returning(TaskRecord.id)
        )
        return result_row.scalar_one_or_none() is not None

    async def update_progress(self, task_id: UUID, progress: int) -> bool:
        """Advance opted-in running tasks; completion alone sets 100 percent."""
        if not 0 <= progress < 100:
            raise ValueError("Running progress must be between 0 and 99")
        statement = (
            update(TaskRecord)
            .where(
                TaskRecord.id == task_id,
                TaskRecord.status == TaskStatus.STARTED,
                TaskRecord.progress.is_not(None),
                TaskRecord.progress <= progress,
            )
            .values(progress=progress, updated_at=utc_now())
            .returning(TaskRecord.id)
        )
        return (await self.session.execute(statement)).scalar_one_or_none() is not None

    async def list(
        self, *, limit: int, offset: int, status: TaskStatus | None = None
    ) -> tuple[list[TaskRecord], int]:
        """Return a stable, bounded page and total count for the same filter."""
        statement = select(TaskRecord)
        count = select(func.count()).select_from(TaskRecord)
        if status is not None:
            statement = statement.where(TaskRecord.status == status)
            count = count.where(TaskRecord.status == status)
        statement = statement.order_by(TaskRecord.created_at.desc(), TaskRecord.id.desc())
        records = await self.session.scalars(statement.limit(limit).offset(offset))
        total = await self.session.scalar(count)
        return list(records), int(total or 0)

    async def cancel(self, task_id: UUID) -> bool:
        """Win a conditional state transition without overwriting a completed task."""
        statement = (
            update(TaskRecord)
            .where(
                TaskRecord.id == task_id,
                TaskRecord.status.in_([TaskStatus.PENDING, TaskStatus.STARTED, TaskStatus.RETRY]),
            )
            .values(status=TaskStatus.CANCELLED, updated_at=utc_now())
            .returning(TaskRecord.id)
        )
        return (await self.session.execute(statement)).scalar_one_or_none() is not None

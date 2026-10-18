"""Public task response contracts."""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.modules.tasks.domain import TaskPayload, TaskResult, TaskStatus, TaskType


class TaskResponse(BaseModel):
    """Expose deliberate fields without returning ORM objects directly."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    celery_task_id: str
    task_type: TaskType
    status: TaskStatus
    created_at: datetime
    updated_at: datetime
    result: TaskResult | None
    error: str | None
    payload: TaskPayload | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    worker_id: UUID | None = None
    worker_name: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def can_cancel(self) -> bool:
        """Expose controls based on application state, not Celery backend guesses."""
        return self.status in (TaskStatus.PENDING, TaskStatus.STARTED, TaskStatus.RETRY)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def can_retry(self) -> bool:
        """Legacy tasks without retained inputs cannot be replayed safely."""
        return self.payload is not None and self.status in (
            TaskStatus.FAILURE,
            TaskStatus.CANCELLED,
        )

    @field_validator("created_at", "updated_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        """SQLite drops offsets; timestamps in this schema are always stored in UTC."""
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class TaskPage(BaseModel):
    """Bounded newest-first task history with optional status filtering."""

    items: list[TaskResponse]
    total: int
    limit: int
    offset: int

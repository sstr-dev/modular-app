"""Framework-independent task contracts and lifecycle values."""

from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TaskStatus(StrEnum):
    """Application lifecycle, stored independently from Celery's result backend."""

    PENDING = "PENDING"
    STARTED = "STARTED"
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    RETRY = "RETRY"
    CANCELLED = "CANCELLED"


class TaskType(StrEnum):
    """Stable dispatch names shared by producers and workers."""

    EXAMPLE = "app.tasks.example"
    ADD = "app.tasks.add"
    PROGRESS = "app.tasks.progress"
    REVERSE = "app.tasks.reverse"


class ExamplePayload(BaseModel):
    """Validated bounded input for the example transformation."""

    model_config = ConfigDict(extra="forbid")
    message: str = Field(default="Hello from the worker", min_length=1, max_length=1000)
    duration_seconds: int = Field(default=0, ge=0, le=60)


class ExampleResult(BaseModel):
    """Small application result retained for status queries."""

    message: str


class AddPayload(BaseModel):
    """Two finite numbers bounded to keep their sum representable."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    a: float = Field(ge=-1e100, le=1e100)
    b: float = Field(ge=-1e100, le=1e100)


class AddResult(BaseModel):
    """The sum produced by the addition worker."""

    sum: float


class ProgressPayload(BaseModel):
    """Process bounded batches, optionally publishing percentage progress."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    steps: int = Field(default=20, ge=1, le=60)
    delay_seconds: float = Field(default=0.25, ge=0.1, le=1)
    report_progress: bool = True


class ProgressResult(BaseModel):
    """Sum of squares calculated incrementally by the progress example."""

    completed_steps: int
    sum_squares: int


class ReversePayload(BaseModel):
    """Reverse text on the dedicated routing-demo worker."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1000)


type TaskPayload = ExamplePayload | AddPayload | ProgressPayload | ReversePayload
type TaskResult = ExampleResult | AddResult | ProgressResult


def task_type(payload: TaskPayload) -> TaskType:
    """Resolve a stable task name from validated input."""
    if isinstance(payload, ReversePayload):
        return TaskType.REVERSE
    if isinstance(payload, ProgressPayload):
        return TaskType.PROGRESS
    return TaskType.ADD if isinstance(payload, AddPayload) else TaskType.EXAMPLE


class TaskDispatcher(Protocol):
    """Abstract the queue transport from application services."""

    async def dispatch(self, task_id: UUID, payload: TaskPayload) -> None:
        """Send a job with a preassigned application/Celery identifier."""
        ...


class DispatchError(RuntimeError):
    """The broker did not confirm dispatch; application status remains inspectable."""

    def __init__(self, task_id: UUID) -> None:
        self.task_id = task_id
        super().__init__("Task dispatch failed")


class TaskNotFoundError(LookupError):
    """No persisted task exists for the requested identifier."""


class TaskConflictError(RuntimeError):
    """The requested control is incompatible with the current task state."""

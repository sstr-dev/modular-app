import uuid
from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from app.core.schemas import Schema

ProjectStatus = Literal["draft", "active", "paused", "completed"]
DispatchStatus = Literal[
    "sending", "printing", "awaiting_confirmation", "completed", "failed", "cancelled"
]
ACTIVE_DISPATCH = ("sending", "printing", "awaiting_confirmation")


def _optional(value: str | None) -> str | None:
    return value.strip() or None if isinstance(value, str) else value


class ProjectFields(Schema):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=10000)
    status: ProjectStatus = "draft"
    priority: int = Field(default=100, ge=0, le=10000)
    auto_dispatch: bool = False
    printer_group: str | None = Field(default=None, max_length=128)
    filament_type: str | None = Field(default=None, max_length=64)
    filament_color: str | None = Field(default=None, max_length=64)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()

    @field_validator("printer_group", "filament_type", "filament_color")
    @classmethod
    def blank_is_none(cls, value: str | None) -> str | None:
        return _optional(value)


class ProjectCreate(ProjectFields):
    pass


class ProjectUpdate(ProjectFields):
    pass


class PartFields(Schema):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    target_qty: int = Field(ge=1, le=1_000_000)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()


class PartCreate(PartFields):
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class PartUpdate(PartFields):
    """completed_qty corrects the counter; omitted keeps it."""

    completed_qty: int | None = Field(default=None, ge=0, le=10_000_000)
    file_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class PartFilePublic(Schema):
    id: uuid.UUID
    filename: str
    printer_model: str | None
    filament_type: str | None
    parts_per_plate: int
    estimated_seconds: float | None


class PartPublic(Schema):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    target_qty: int
    completed_qty: int
    in_progress_qty: int
    remaining_qty: int
    position: int
    files: list[PartFilePublic]
    currency: str | None = None
    # Per piece from the cheapest part file with default prices.
    estimated_unit_cost: float | None = None
    # Cost of all dispatched prints, failed ones included.
    actual_cost: float | None = None
    # Cost of settled prints per good piece.
    unit_cost: float | None = None
    good_qty: int = 0


class ProjectPublic(Schema):
    id: uuid.UUID
    name: str
    description: str
    status: ProjectStatus
    priority: int
    auto_dispatch: bool
    printer_group: str | None
    filament_type: str | None
    filament_color: str | None
    created_at: datetime
    updated_at: datetime
    target_qty: int
    completed_qty: int
    part_count: int
    open_parts: int
    currency: str | None = None
    # Target quantity at estimated unit cost; None if a part has no estimate.
    estimated_cost: float | None = None
    actual_cost: float | None = None
    unit_cost: float | None = None


class ProjectDetail(ProjectPublic):
    parts: list[PartPublic]


class ProjectsPublic(Schema):
    data: list[ProjectPublic]
    count: int


class DispatchPublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    part_id: uuid.UUID
    part_name: str
    project_id: uuid.UUID
    project_name: str
    printer_id: uuid.UUID
    printer_name: str
    file_id: uuid.UUID | None
    print_job_id: uuid.UUID | None
    filename: str
    parts_per_plate: int
    status: DispatchStatus
    good_qty: int | None
    error: str | None
    automatic: bool
    actor: str | None
    created_at: datetime
    finished_at: datetime | None
    confirmed_at: datetime | None


class DispatchesPublic(Schema):
    data: list[DispatchPublic]
    count: int


class DispatchInput(Schema):
    model_config = ConfigDict(extra="forbid")
    printer_id: uuid.UUID
    file_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the part file matching the printer"
    )


class ConfirmInput(Schema):
    model_config = ConfigDict(extra="forbid")
    good_qty: int = Field(ge=0, le=100_000)
    release: bool = Field(
        default=True, description="Release the printer for the next print"
    )


class DispatchRunResult(Schema):
    dispatched: int

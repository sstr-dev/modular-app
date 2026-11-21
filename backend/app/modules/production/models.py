"""Production planning: projects, parts, part files and dispatched prints."""

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Text, Uuid
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


def _created() -> Column[datetime]:
    return Column(DateTime(timezone=True), nullable=False)


class Project(ORMModel, table=True):
    __tablename__ = "production_project"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=128)
    description: str = Field(default="", sa_column=Column(Text, nullable=False))
    # draft | active | paused | completed
    status: str = Field(default="draft", max_length=16, index=True)
    # Lower numbers are dispatched first.
    priority: int = 100
    auto_dispatch: bool = False
    printer_group: str | None = Field(default=None, max_length=128)
    filament_type: str | None = Field(default=None, max_length=64)
    filament_color: str | None = Field(default=None, max_length=64)
    created_at: datetime = Field(default_factory=get_datetime_utc, sa_column=_created())
    updated_at: datetime = Field(default_factory=get_datetime_utc, sa_column=_created())


class Part(ORMModel, table=True):
    __tablename__ = "production_part"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    project_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("production_project.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(max_length=128)
    target_qty: int = Field(ge=1)
    completed_qty: int = 0
    position: int = 0
    created_at: datetime = Field(default_factory=get_datetime_utc, sa_column=_created())


class PartFile(ORMModel, table=True):
    """Print file usable for a part, typically one per printer model."""

    __tablename__ = "production_part_file"

    part_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("production_part.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    file_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("print_file.id", ondelete="CASCADE"), primary_key=True
        )
    )


class Dispatch(ORMModel, table=True):
    """One plate of a part on one printer.

    sending -> printing -> awaiting_confirmation -> completed, or failed/cancelled.
    """

    __tablename__ = "production_dispatch"
    __table_args__ = (
        Index("ix_production_dispatch_printer_status", "printer_id", "status"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    part_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("production_part.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    printer_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("printer.id", ondelete="CASCADE"), nullable=False
        )
    )
    file_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(), ForeignKey("print_file.id", ondelete="SET NULL"), nullable=True
        ),
    )
    print_job_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(), ForeignKey("print_job.id", ondelete="SET NULL"), nullable=True
        ),
    )
    filename: str = Field(max_length=255)
    parts_per_plate: int = Field(ge=1)
    status: str = Field(default="sending", max_length=32)
    good_qty: int | None = None
    error: str | None = Field(default=None, max_length=1024)
    automatic: bool = False
    actor: str | None = Field(default=None, max_length=255)
    created_at: datetime = Field(default_factory=get_datetime_utc, sa_column=_created())
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    confirmed_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )

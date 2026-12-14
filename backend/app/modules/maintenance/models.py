import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class MaintenanceTask(ORMModel, table=True):
    """Recurring maintenance of one printer or one asset.

    Due after `interval_hours` print hours (printers only) and/or
    `interval_days` days since `last_done_at`, whichever comes first.
    `due_notified_at` marks that the due event was sent; marking the task done
    or changing it clears it, so every due period notifies once (restart-safe).
    """

    __tablename__ = "maintenance_task"
    __table_args__ = (
        Index("ix_maintenance_task_printer_id", "printer_id"),
        Index("ix_maintenance_task_asset_id", "asset_id"),
        CheckConstraint(
            "(printer_id IS NULL) <> (asset_id IS NULL)",
            name="ck_maintenance_task_subject",
        ),
        CheckConstraint(
            "interval_hours IS NOT NULL OR interval_days IS NOT NULL",
            name="ck_maintenance_task_interval",
        ),
        CheckConstraint(
            "interval_hours IS NULL OR printer_id IS NOT NULL",
            name="ck_maintenance_task_hours_printer",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    printer_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(), ForeignKey("printer.id", ondelete="CASCADE"), nullable=True
        ),
    )
    asset_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(), ForeignKey("asset.id", ondelete="CASCADE"), nullable=True
        ),
    )
    name: str = Field(max_length=128)
    description: str = Field(default="", sa_column=Column(Text, nullable=False))
    interval_hours: float | None = Field(default=None, gt=0)
    interval_days: int | None = Field(default=None, ge=1)
    hold_when_due: bool = False
    last_done_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    due_notified_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MaintenanceTemplate(ORMModel, table=True):
    """Named set of maintenance tasks for printers or for assets.

    `tasks` holds task fields without dates (name, description, intervals,
    hold_when_due). Applying a template adds the tasks to printers or assets,
    counting from now; nothing stays linked to the template.
    """

    __tablename__ = "maintenance_template"
    __table_args__ = (
        UniqueConstraint("kind", "name", name="uq_maintenance_template_kind_name"),
        CheckConstraint(
            "kind IN ('printer', 'asset')", name="ck_maintenance_template_kind"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    kind: str = Field(max_length=16)
    name: str = Field(max_length=128)
    tasks: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

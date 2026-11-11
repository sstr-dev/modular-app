import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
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


class Printer(ORMModel, table=True):
    __tablename__ = "printer"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: int = 1
    name: str = Field(max_length=128)
    provider: str = Field(max_length=64)
    provider_variant: str | None = Field(default=None, max_length=128)
    provider_parms: dict = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    model: str | None = Field(default=None, max_length=256)
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    group: str | None = Field(default=None, max_length=128, index=True)
    detected_model: str | None = Field(default=None, max_length=256)
    detected_name: str | None = Field(default=None, max_length=256)
    detected_version: str | None = Field(default=None, max_length=256)
    detected_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    # Operational state; changing it never bumps the inventory version.
    is_active: bool = Field(default=True, index=True)
    is_held: bool = False
    decommissioned_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    decommission_note: str | None = Field(default=None, max_length=2000)
    # Names from the filament library; kept as text so deleting entries is safe.
    loaded_material: str | None = Field(default=None, max_length=64)
    loaded_color: str | None = Field(default=None, max_length=64)
    # Spoolman spool that receives this printer's filament usage.
    spoolman_spool_id: int | None = None
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class PrintJob(ORMModel, table=True):
    """Print recorded from live state reports; durable, unlike the Redis buffer."""

    __tablename__ = "print_job"
    __table_args__ = (
        Index("ix_print_job_printer_started", "printer_id", "started_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    printer_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("printer.id", ondelete="CASCADE"), nullable=False
        )
    )
    filename: str = Field(default="", max_length=1024)
    state: str = Field(max_length=32)
    message: str | None = Field(default=None, max_length=4096)
    progress: float | None = None
    print_duration: float | None = None
    estimated_duration: float | None = None
    filament_used_mm: float | None = None
    # Usage written to Spoolman for this print (prevents double booking).
    spoolman_spool_id: int | None = None
    spoolman_reported_mm: float | None = None
    started_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_observed_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )


class PrinterLogEntry(ORMModel, table=True):
    """Operator notes and operational actions per printer."""

    __tablename__ = "printer_log"
    __table_args__ = (
        Index("ix_printer_log_printer_created", "printer_id", "created_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    printer_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("printer.id", ondelete="CASCADE"), nullable=False
        )
    )
    kind: str = Field(max_length=32)
    note: str = Field(default="", sa_column=Column(Text, nullable=False))
    actor: str | None = Field(default=None, max_length=255)
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class FilamentType(ORMModel, table=True):
    """Canonical material, e.g. PLA or PETG."""

    __tablename__ = "filament_type"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=64, unique=True)


class FilamentColor(ORMModel, table=True):
    """Color of one material, with an optional hex swatch."""

    __tablename__ = "filament_color"
    __table_args__ = (UniqueConstraint("type_id", "name"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    type_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("filament_type.id", ondelete="CASCADE"), nullable=False
        )
    )
    name: str = Field(max_length=64)
    hex_color: str | None = Field(default=None, max_length=7)


class PrintFile(ORMModel, table=True):
    """Uploaded G-code; bytes live in PRINT_FILES_DIR/<id>.<extension>."""

    __tablename__ = "print_file"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    filename: str = Field(max_length=255, index=True)
    size: int
    sha256: str = Field(max_length=64)
    slicer: str | None = Field(default=None, max_length=128)
    printer_model: str | None = Field(default=None, max_length=128)
    filament_type: str | None = Field(default=None, max_length=64)
    filament_brand: str | None = Field(default=None, max_length=64)
    estimated_seconds: float | None = None
    filament_used_mm: float | None = None
    filament_used_g: float | None = None
    layer_height: float | None = None
    nozzle_diameter: float | None = None
    parts_per_plate: int = 1
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    uploaded_by: str | None = Field(default=None, max_length=255)
    uploaded_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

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


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


class Printer(ORMModel, table=True):
    __tablename__ = "printer"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: int = 1
    name: str = Field(max_length=128)
    provider: str = Field(max_length=64)
    provider_variant: str | None = Field(default=None, max_length=128)
    provider_parms: dict[str, Any] = Field(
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
    # Tools (extruders); 1 for single-nozzle printers, e.g. 8 for a Prusa INDX.
    tool_count: int = Field(default=1, ge=1, le=16)
    # Inventory spool (Spoolman or FilaMan) that receives tool 0's usage.
    spool_provider: str | None = Field(default=None, max_length=32)
    spool_id: int | None = None
    # Filament profile of tool 0 (FilamentProfile.id, no foreign key: synced
    # profiles come and go); set with the spool or chosen directly.
    profile_id: uuid.UUID | None = Field(default=None, sa_column=Column(Uuid()))
    # Tools 1..n-1 keyed by index: material, color, spool_provider, spool_id,
    # profile_id (string).
    # Tool 0 uses the columns above, so single-tool printers are unchanged.
    tool_slots: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False, default=dict)
    )
    # Cost overrides; None uses PrinterCostSettings. Changing them never bumps
    # the inventory version (agents do not use them).
    power_watts: float | None = Field(default=None, ge=0)
    hourly_rate: float | None = Field(default=None, ge=0)
    # Smart plug measuring this printer (energy.EnergyMeter), read by the
    # backend; not part of the agent configuration.
    energy_meter: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # Cameras read by the backend's proxy (camera.config.CameraStored; the
    # passwords are DB_ENC_KEY tokens). Not part of the agent configuration.
    cameras: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default="[]"),
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

    @property
    def tools(self) -> list[dict[str, Any]]:
        """Every tool's loaded filament and spool; index = slicer tool (T0..)."""
        result = [
            {
                "index": 0,
                "material": self.loaded_material,
                "color": self.loaded_color,
                "spool_provider": self.spool_provider,
                "spool_id": self.spool_id,
                "profile_id": self.profile_id,
            }
        ]
        slots = self.tool_slots or {}
        for index in range(1, max(1, self.tool_count)):
            slot = slots.get(str(index)) or {}
            result.append(
                {
                    "index": index,
                    "material": slot.get("material"),
                    "color": slot.get("color"),
                    "spool_provider": slot.get("spool_provider"),
                    "spool_id": slot.get("spool_id"),
                    "profile_id": _uuid(slot.get("profile_id")),
                }
            )
        return result

    def set_tool(self, index: int, **changes: Any) -> None:
        """Update one tool; keys: material, color, spool_provider, spool_id,
        profile_id."""
        if not 0 <= index < self.tool_count:
            raise ValueError("Unknown tool")
        if index != 0 and changes.get("profile_id") is not None:
            changes["profile_id"] = str(changes["profile_id"])
        if index == 0:
            for key, value in changes.items():
                column = {"material": "loaded_material", "color": "loaded_color"}
                setattr(self, column.get(key, key), value)
            return
        slots = dict(self.tool_slots or {})
        slot = {**slots.get(str(index), {}), **changes}
        slot = {key: value for key, value in slot.items() if value is not None}
        if slot:
            slots[str(index)] = slot
        else:
            slots.pop(str(index), None)
        # Reassign so SQLAlchemy detects the JSON change.
        self.tool_slots = slots

    def trim_tools(self) -> None:
        """Drop assignments of tools beyond tool_count."""
        self.tool_slots = {
            key: value
            for key, value in (self.tool_slots or {}).items()
            if key.isdigit() and 0 < int(key) < self.tool_count
        }


class PrintJob(ORMModel, table=True):
    """Print recorded from live state reports; durable, unlike the Redis buffer."""

    __tablename__ = "print_job"
    __table_args__ = (
        Index("ix_print_job_printer_started", "printer_id", "started_at"),
        Index(
            "uq_print_job_printer_source",
            "printer_id",
            "source_job_id",
            unique=True,
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    printer_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(), ForeignKey("printer.id", ondelete="CASCADE"), nullable=False
        )
    )
    filename: str = Field(default="", max_length=1024)
    state: str = Field(max_length=32)
    # Job ID in the printer's own history (e.g. Moonraker), set when imported
    # from it or matched to it; prevents importing a print twice.
    source_job_id: str | None = Field(default=None, max_length=128)
    message: str | None = Field(default=None, max_length=4096)
    progress: float | None = None
    print_duration: float | None = None
    estimated_duration: float | None = None
    filament_used_mm: float | None = None
    # Slicer metadata reported by the agent from the printed file (e.g. .bgcode
    # on PrusaLink): gcode.GcodeMetadata fields, used when no print file matches.
    file_metadata: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    # Per-tool usage assigned when the print closed, see inventory.FilamentUsage.
    filament_usage: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, default=list)
    )
    # Set once usage was evaluated; prevents double booking in the inventory.
    usage_recorded_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    # Measured energy of the print (e.g. a smart plug); None estimates it from
    # the printer's average power draw.
    energy_kwh: float | None = None
    # Cost snapshot (costs.PrintCost) taken when the print closed, so later
    # price changes do not rewrite history; recalculation is explicit.
    cost: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    started_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_observed_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )


class SpoolThreshold(ORMModel, table=True):
    """Low-stock threshold of one inventory spool (overrides its material)."""

    __tablename__ = "spool_threshold"

    provider: str = Field(max_length=32, primary_key=True)
    spool_id: int = Field(primary_key=True)
    low_stock_g: float = Field(ge=0)
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class TagBinding(ORMModel, table=True):
    """NFC tag UID assigned to an inventory spool or a filament profile.

    With FilaMan the spool's own RFID fields hold spool assignments; this table
    holds profile assignments and spool assignments for other inventories.
    """

    __tablename__ = "tag_binding"
    __table_args__ = (
        CheckConstraint(
            "(spool_id IS NULL) <> (profile_id IS NULL)",
            name="ck_tag_binding_one_target",
        ),
    )

    # Hex, upper case, without separators (ISO 15693: MSB first, E0...).
    uid: str = Field(max_length=32, primary_key=True)
    provider: str | None = Field(default=None, max_length=32)
    spool_id: int | None = None
    profile_id: uuid.UUID | None = Field(default=None, sa_column=Column(Uuid()))
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class LocalSpool(ORMModel, table=True):
    """Spool of the built-in inventory, used while FilaMan/Spoolman are not set.

    Empty descriptive fields inherit from the filament profile at read time,
    so profile changes apply to its spools (see `inventory/local.py`).
    """

    __tablename__ = "local_spool"

    id: int | None = Field(default=None, primary_key=True)
    profile_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            Uuid(), ForeignKey("filament_profile.id", ondelete="SET NULL")
        ),
    )
    name: str | None = Field(default=None, max_length=128)
    vendor: str | None = Field(default=None, max_length=128)
    material: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, max_length=7)
    # Net filament when new and left now, and the empty spool (tare), in grams.
    initial_weight: float | None = Field(default=None, ge=0)
    remaining_weight: float | None = Field(default=None, ge=0)
    spool_weight: float | None = Field(default=None, ge=0)
    diameter_mm: float | None = Field(default=None, gt=0)
    density: float | None = Field(default=None, gt=0)
    location: str | None = Field(default=None, max_length=128)
    # Purchase price of the spool; prices its material over the profile price.
    price: float | None = Field(default=None, ge=0)
    # Life cycle as in FilaMan: new, opened, drying, active, empty, archived.
    status: str = Field(default="new", max_length=32)
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class NfcReaderSetting(ORMModel, table=True):
    """Scan action of an NFC reader (agent module instance `nfc`).

    With a printer, a scanned tag's spool (or profile) is assigned to that
    printer's tool, e.g. for a reader mounted at the printer.
    """

    __tablename__ = "nfc_reader"

    instance_id: uuid.UUID = Field(sa_column=Column(Uuid(), primary_key=True))
    printer_id: uuid.UUID | None = Field(default=None, sa_column=Column(Uuid()))
    tool: int = Field(default=0, ge=0, lt=16)
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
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
    # None uses PrinterCostSettings.filament_price_per_kg.
    price_per_kg: float | None = Field(default=None, ge=0)
    # g/cm³ to convert lengths to weights; None uses a material default.
    density: float | None = Field(default=None, gt=0)
    # Low-stock warning threshold in grams for spools of this material; None
    # uses the inventory setting.
    low_stock_g: float | None = Field(default=None, ge=0)


class PrinterCostSettings(ORMModel, table=True):
    """Prices for print cost calculation; a single row (id 1)."""

    __tablename__ = "printer_cost_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_printer_cost_settings_singleton"),
    )

    id: int = Field(default=1, primary_key=True)
    currency: str = Field(default="EUR", max_length=3)
    energy_price_per_kwh: float = Field(default=0.30, ge=0)
    filament_price_per_kg: float = Field(default=25.0, ge=0)
    # Average draw while printing; heated bed included.
    power_watts: float = Field(default=120.0, ge=0)
    # Depreciation and maintenance per print hour.
    hourly_rate: float = Field(default=0.0, ge=0)
    filament_diameter_mm: float = Field(default=1.75, gt=0)


class FilamentProfile(ORMModel, table=True):
    """Filament product with print settings (temperatures, drying, tuning).

    Local profiles have no provider. With FilaMan or Spoolman configured, synced
    profiles cache the provider's filament (`provider`, `external_id`); fields
    the provider stores are written back there, the others stay local.
    """

    __tablename__ = "filament_profile"
    __table_args__ = (
        UniqueConstraint(
            "provider", "external_id", name="uq_filament_profile_provider_external"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    provider: str | None = Field(default=None, max_length=32)
    external_id: str | None = Field(default=None, max_length=64)
    name: str = Field(max_length=128)
    manufacturer: str | None = Field(default=None, max_length=128)
    # Library material name (FilamentType.name), e.g. PLA.
    material: str = Field(max_length=64, index=True)
    color_name: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, max_length=7)
    sku: str | None = Field(default=None, max_length=128)
    diameter_mm: float = Field(default=1.75, gt=0)
    density: float | None = Field(default=None, gt=0)
    nozzle_temp_min: float | None = None
    nozzle_temp_max: float | None = None
    bed_temp_min: float | None = None
    bed_temp_max: float | None = None
    chamber_temp: float | None = None
    fan_min_percent: float | None = None
    fan_max_percent: float | None = None
    drying_temp: float | None = None
    drying_hours: float | None = None
    max_volumetric_speed: float | None = None
    flow_ratio: float | None = None
    pressure_advance: float | None = None
    # Net filament per spool and empty spool, in grams.
    filament_weight_g: float | None = None
    spool_weight_g: float | None = None
    price_per_kg: float | None = None
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    synced_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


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
    # Tools the file was sliced for and per-tool usage (gcode.ToolUsage dicts).
    tool_count: int | None = None
    tools: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, default=list)
    )
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    uploaded_by: str | None = Field(default=None, max_length=255)
    uploaded_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class PrintMedia(ORMModel, table=True):
    """Camera image or timelapse of a print (content in blob storage)."""

    __tablename__ = "print_media"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    job_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid(),
            ForeignKey("print_job.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    camera_id: str = Field(max_length=32)
    camera_name: str = Field(max_length=64)
    # snapshot (print end) or timelapse
    kind: str = Field(max_length=16)
    media_type: str = Field(max_length=64)
    sha256: str = Field(max_length=64)
    size: int
    frames: int | None = None
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

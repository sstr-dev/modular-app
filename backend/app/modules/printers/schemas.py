import uuid
from datetime import datetime
from typing import Any

from pydantic import ConfigDict, Field, JsonValue, field_validator

from app.core.schemas import Schema
from app.modules.printers.inventory.usage import FilamentUsage
from app.modules.printers.power.costs import PrintCost


class PrinterFields(Schema):
    model_config = ConfigDict(extra="forbid", from_attributes=True, allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    provider_variant: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=256)
    notes: str = Field(default="", max_length=10000)
    group: str | None = Field(default=None, max_length=128)
    tool_count: int = Field(
        default=1, ge=1, le=16, description="Tools (extruders), e.g. 8 for Prusa INDX"
    )

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()


class PrinterCreate(PrinterFields):
    provider_parms: dict[str, JsonValue] = Field(
        default_factory=dict,
        repr=False,
        max_length=100,
        description="Write-only provider connection configuration, including credentials",
    )


class PrinterUpdate(PrinterFields):
    tool_count: int | None = Field(  # type: ignore[assignment]
        default=None, ge=1, le=16, description="Omitted/null keeps the tool count"
    )
    merge_provider_parms: bool = False
    version: int = Field(ge=1, description="Current version; stale versions return 409")
    provider_parms: dict[str, JsonValue] | None = Field(
        default=None,
        repr=False,
        max_length=100,
        description="Omitted/null preserves existing parameters; an object replaces them",
    )


class ToolSlot(Schema):
    """Loaded filament and inventory spool of one tool (T0, T1, ...)."""

    model_config = ConfigDict(from_attributes=True)
    index: int
    material: str | None = None
    color: str | None = None
    spool_provider: str | None = None
    spool_id: int | None = None
    profile_id: uuid.UUID | None = None


class PrinterPublic(PrinterFields):
    provider_settings: dict[str, JsonValue] = Field(
        default_factory=dict, validation_alias="provider_parms"
    )

    @field_validator("provider_settings", mode="before")
    @classmethod
    def editable_settings(cls, value: dict[str, Any]) -> dict[str, Any]:
        # Expose only known non-credential settings, never arbitrary provider data.
        from urllib.parse import urlsplit

        result: dict[str, Any] = {}
        for key in ("url", "websocket"):
            if key not in value:
                continue
            item = value[key]
            if key == "url":
                try:
                    parsed = urlsplit(item)
                    if (
                        parsed.username
                        or parsed.password
                        or parsed.query
                        or parsed.fragment
                    ):
                        continue
                except ValueError, TypeError:
                    continue
                result[key] = item
            elif isinstance(item, dict):
                result[key] = {
                    name: item[name]
                    for name in (
                        "enabled",
                        "capture_events",
                        "objects",
                        "request_timeout",
                        "ping_interval",
                        "status_interval",
                    )
                    if name in item
                }
                if "url" in item:
                    result[key].update(cls.editable_settings({"url": item["url"]}))
                if isinstance(item.get("logging"), dict):
                    result[key]["logging"] = {
                        name: item["logging"][name]
                        for name in ("send", "receive", "events", "payload", "level")
                        if name in item["logging"]
                    }
        return result

    id: uuid.UUID
    version: int
    detected_model: str | None
    detected_name: str | None
    detected_version: str | None
    detected_at: datetime | None
    is_active: bool
    is_held: bool
    decommissioned_at: datetime | None
    decommission_note: str | None
    loaded_material: str | None
    loaded_color: str | None
    spool_provider: str | None
    spool_id: int | None
    tools: list[ToolSlot]
    power_watts: float | None = None
    hourly_rate: float | None = None
    created_at: datetime
    updated_at: datetime


class PrintersPublic(Schema):
    data: list[PrinterPublic]
    count: int


class PrinterOperationInput(Schema):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=2000)


class PrinterNoteInput(Schema):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=10000)

    @field_validator("note")
    @classmethod
    def nonblank_note(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Note must not be blank")
        return value.strip()


class PrintJobPublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    printer_id: uuid.UUID
    filename: str
    state: str
    source_job_id: str | None = None
    message: str | None
    progress: float | None
    print_duration: float | None
    estimated_duration: float | None
    filament_used_mm: float | None
    filament_usage: list[FilamentUsage]
    usage_recorded_at: datetime | None
    energy_kwh: float | None = None
    cost: PrintCost | None = None
    started_at: datetime
    finished_at: datetime | None
    last_observed_at: datetime


class PrintJobsPublic(Schema):
    data: list[PrintJobPublic]
    count: int


class PrintJobOverview(PrintJobPublic):
    printer_name: str


class PrintJobTotals(Schema):
    prints: int
    completed: int
    failed: int
    hours: float
    material_g: float
    energy_kwh: float
    cost: float
    currency: str | None
    # Matching prints without a cost snapshot (not in cost/energy/material).
    without_cost: int


class PrintJobsOverview(Schema):
    data: list[PrintJobOverview]
    count: int
    totals: PrintJobTotals


class PrinterLogEntryPublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    printer_id: uuid.UUID
    kind: str
    note: str
    actor: str | None
    created_at: datetime


class PrinterLogPublic(Schema):
    data: list[PrinterLogEntryPublic]
    count: int


def _name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Name must not be blank")
    return value


class FilamentTypeInput(Schema):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _name(value)


class FilamentTypePublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    price_per_kg: float | None = None
    density: float | None = None
    low_stock_g: float | None = None


class FilamentTypeCosts(Schema):
    """Null uses the default price, the material's typical density or the
    inventory's low-stock threshold."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    price_per_kg: float | None = Field(default=None, ge=0, le=100_000)
    density: float | None = Field(default=None, gt=0, le=20)
    low_stock_g: float | None = Field(default=None, ge=0, le=100_000)


class FilamentColorInput(Schema):
    model_config = ConfigDict(extra="forbid")
    type_id: uuid.UUID
    name: str = Field(min_length=1, max_length=64)
    hex_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _name(value)


class FilamentColorPublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    type_id: uuid.UUID
    name: str
    hex_color: str | None


class FilamentLibrary(Schema):
    types: list[FilamentTypePublic]
    colors: list[FilamentColorPublic]


class LoadedFilamentInput(Schema):
    """Both null clears the loaded filament; a color requires a material."""

    model_config = ConfigDict(extra="forbid")
    tool: int = Field(default=0, ge=0, lt=16)
    material: str | None = Field(default=None, max_length=64)
    color: str | None = Field(default=None, max_length=64)
    # Omitted keeps the tool's filament profile; null clears it.
    profile_id: uuid.UUID | None = None


class PrintFileTool(Schema):
    """Slicer values of one tool in a multi-tool print file."""

    index: int
    filament_type: str | None = None
    color_hex: str | None = None
    used_mm: float | None = None
    used_g: float | None = None
    nozzle_diameter: float | None = None


class PrintFilePublic(Schema):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    size: int
    sha256: str
    slicer: str | None
    printer_model: str | None
    filament_type: str | None
    filament_brand: str | None
    estimated_seconds: float | None
    filament_used_mm: float | None
    filament_used_g: float | None
    layer_height: float | None
    nozzle_diameter: float | None
    parts_per_plate: int
    tool_count: int | None
    tools: list[PrintFileTool]
    notes: str
    uploaded_by: str | None
    uploaded_at: datetime
    # One plate with default prices; set in list responses.
    estimated_cost: PrintCost | None = None


class PrintFilesPublic(Schema):
    data: list[PrintFilePublic]
    count: int


class PrintFileUpdate(Schema):
    """Editable fields; omitted fields stay unchanged."""

    model_config = ConfigDict(extra="forbid")
    printer_model: str | None = Field(default=None, max_length=128)
    filament_type: str | None = Field(default=None, max_length=64)
    parts_per_plate: int | None = Field(default=None, ge=1, le=10000)
    notes: str | None = Field(default=None, max_length=10000)


class SendFileInput(Schema):
    model_config = ConfigDict(extra="forbid")
    file_id: uuid.UUID
    start: bool = True


class PrinterGroup(Schema):
    name: str
    printers: int
    active: int


class ImportRow(Schema):
    row: int
    name: str | None
    status: str  # created | exists | invalid | ready
    error: str | None = None


class ImportResult(Schema):
    dry_run: bool
    created: int
    rows: list[ImportRow]

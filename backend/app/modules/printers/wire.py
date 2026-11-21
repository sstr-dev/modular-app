"""Provider-independent printer wire contract v1 (mirrored for standalone agent)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationInfo,
    field_validator,
)

from app.core.schemas import STRICT_RESPONSE_SCHEMA


class PrinterEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    schema_version: Literal[1] = 1
    printer_id: str
    printer_version: int = Field(ge=1)
    observed_at: str

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_version(cls, value: object) -> int:
        if type(value) is not int:
            raise ValueError("Schema version must be an integer")
        return value

    @field_validator("printer_id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        return str(uuid.UUID(value))

    @field_validator("observed_at")
    @classmethod
    def utc_time(cls, value: str) -> str:
        observed = datetime.fromisoformat(value)
        if observed.tzinfo is None:
            raise ValueError("Observation must include a timezone")
        return observed.astimezone(UTC).isoformat()


class PrinterIdentity(PrinterEnvelope):
    kind: Literal["identity"] = "identity"
    name: str | None = Field(default=None, max_length=256)
    model: str | None = Field(default=None, max_length=256)
    firmware_version: str | None = Field(default=None, max_length=256)
    source_body: dict[str, JsonValue] | None = None


class PrinterTemperature(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=128)
    current: float | None = None
    target: float | None = None


class PrinterMaterialSlot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, **STRICT_RESPONSE_SCHEMA)
    id: str = Field(min_length=1, max_length=128)
    source_material_id: str | None = Field(default=None, max_length=128)
    source_color: str | None = Field(default=None, max_length=128)
    source_spool_id: str | None = Field(default=None, max_length=256)
    remaining_percent: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Remaining filament reported by the unit",
    )


class PrinterMaterialUnit(BaseModel):
    """A material unit (e.g. Creality CFS box) with its environment readings."""

    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, **STRICT_RESPONSE_SCHEMA
    )
    id: str = Field(min_length=1, max_length=128)
    temperature: float | None = None
    humidity: float | None = Field(default=None, ge=0, le=100)


class PrinterState(PrinterEnvelope):
    kind: Literal["state"] = "state"
    state: Literal[
        "unknown", "idle", "printing", "paused", "completed", "cancelled", "error"
    ] = "unknown"
    message: str | None = Field(default=None, max_length=4096)
    filename: str | None = Field(default=None, max_length=1024)
    progress: float | None = Field(default=None, ge=0, le=1)
    print_duration: float | None = Field(default=None, ge=0)
    estimated_duration: float | None = Field(
        default=None, ge=0, description="Estimated total print duration in seconds"
    )
    current_layer: int | None = Field(default=None, ge=0)
    total_layers: int | None = Field(default=None, ge=1)
    current_object: str | None = Field(default=None, min_length=1, max_length=1024)
    active_tool: str | None = Field(default=None, min_length=1, max_length=128)
    filament_used_mm: float | None = Field(default=None, ge=0)
    active_material_slot: str | None = Field(default=None, min_length=1, max_length=128)
    last_material_slot: str | None = Field(default=None, min_length=1, max_length=128)
    material_slots: list[PrinterMaterialSlot] = Field(
        default_factory=list, max_length=100
    )
    material_units: list[PrinterMaterialUnit] = Field(
        default_factory=list, max_length=16
    )
    temperatures: list[PrinterTemperature] = Field(default_factory=list, max_length=100)
    # Raw slicer metadata of the printed file (e.g. read from .bgcode on the
    # printer) for prints not sent by the app; interpreted by the backend.
    file_metadata: (
        dict[
            Annotated[str, Field(min_length=1, max_length=64)],
            Annotated[str, Field(max_length=2048)],
        ]
        | None
    ) = Field(default=None, max_length=32)


class PrinterConnection(PrinterEnvelope):
    kind: Literal["connection"] = "connection"
    connection: Literal["online", "offline", "unknown"]


PrinterMessage: TypeAdapter[PrinterIdentity | PrinterState | PrinterConnection] = (
    TypeAdapter(
        Annotated[
            PrinterIdentity | PrinterState | PrinterConnection,
            Field(discriminator="kind"),
        ]
    )
)


class PrinterHistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class PrinterTemperatureRequest(BaseModel):
    """Set a heater target; 0 turns the heater off."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    heater: Literal["nozzle", "bed"]
    tool: int = Field(default=0, ge=0, lt=16)
    target: float = Field(ge=0, le=350)

    @field_validator("target")
    @classmethod
    def bed_limit(cls, value: float, info: ValidationInfo) -> float:
        if info.data.get("heater") == "bed" and value > 150:
            raise ValueError("Bed target must not exceed 150 °C")
        return value


class PrinterSpeedRequest(BaseModel):
    """Print speed factor in percent (M220)."""

    model_config = ConfigDict(extra="forbid", strict=True)
    percent: int = Field(ge=10, le=300)


class PrinterJob(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=128)
    filename: str = Field(max_length=1024)
    state: Literal[
        "unknown", "printing", "completed", "cancelled", "failed", "interrupted"
    ]
    started_at: str | None = None
    finished_at: str | None = None
    print_duration: float | None = Field(default=None, ge=0)
    total_duration: float | None = Field(default=None, ge=0)
    filament_used_mm: float | None = Field(default=None, ge=0)

    @field_validator("started_at", "finished_at")
    @classmethod
    def valid_time(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("History timestamp must include a timezone")
        return parsed.astimezone(UTC).isoformat()


class PrinterHistory(PrinterEnvelope):
    kind: Literal["history"] = "history"
    skip: int = Field(ge=0)
    limit: int = Field(ge=1, le=50)
    has_more: bool
    data: list[PrinterJob] = Field(max_length=50)

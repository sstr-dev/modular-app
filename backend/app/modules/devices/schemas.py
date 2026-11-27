import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.devices.config import get_settings

DeviceKind = Literal["station"]
PIN_PATTERN = r"^\d{4,8}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", **STRICT_RESPONSE_SCHEMA)


def _strip_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("Name must not be blank")
    return value


# Device side ---------------------------------------------------------------


class PairingRequest(StrictModel):
    kind: DeviceKind = "station"
    firmware: str | None = Field(default=None, max_length=64)


class PairingStarted(StrictModel):
    pairing_id: uuid.UUID
    secret: str = Field(description="Keep on the device; needed to fetch the token.")
    code: str = Field(description="6 digits to show on the device display.")
    expires_at: datetime
    poll_seconds: int


class PairingPoll(StrictModel):
    secret: str = Field(min_length=16, max_length=128)


class PinHash(StrictModel):
    """PBKDF2-HMAC-SHA256 of the PIN for the device's local settings page;
    the device stores only this, never the PIN."""

    salt: str = Field(description="Hex.")
    hash: str = Field(description="Hex, 32 bytes.")
    iterations: int


class PairingStatus(StrictModel):
    status: Literal["pending", "approved"]
    device_id: uuid.UUID | None = None
    token: str | None = Field(
        default=None,
        description="Long-lived device token, once approved. Store it; it has no expiry.",
    )
    pin: PinHash | None = Field(
        default=None, description="Local page PIN set by the admin, once approved."
    )


MAX_INVENTORY_KEYS = 40
MAX_INVENTORY_KEY = 40
MAX_INVENTORY_TEXT = 128
InventoryValue = str | int | float | bool | None


def _check_inventory(value: dict[str, InventoryValue]) -> dict[str, InventoryValue]:
    """Flexible but bounded: new firmware may add keys without a server update."""
    if len(value) > MAX_INVENTORY_KEYS:
        raise ValueError(f"At most {MAX_INVENTORY_KEYS} inventory entries")
    for key, item in value.items():
        if not key or len(key) > MAX_INVENTORY_KEY:
            raise ValueError(f"Inventory keys need 1-{MAX_INVENTORY_KEY} characters")
        if isinstance(item, str) and len(item) > MAX_INVENTORY_TEXT:
            raise ValueError(
                f"Inventory texts have at most {MAX_INVENTORY_TEXT} characters"
            )
    return value


class Heartbeat(StrictModel):
    firmware: str | None = Field(default=None, max_length=64)
    rssi: int | None = Field(default=None, ge=-127, le=0)
    uptime_s: int | None = Field(default=None, ge=0)
    free_heap: int | None = Field(default=None, ge=0)
    inventory: dict[str, InventoryValue] | None = Field(
        default=None,
        description=(
            "Hardware/software details (chip, flash, reader, ...); send after "
            "start and when they change. Replaces the stored inventory."
        ),
    )

    has_command_key: bool | None = Field(
        default=None,
        description=(
            "Whether the device holds a key for signed server requests; false "
            "asks for a new one. Omitted by firmware without a local API."
        ),
    )
    update_error: str | None = Field(
        default=None,
        max_length=128,
        description="Why the last firmware update failed; sent once afterwards.",
    )

    _inventory = field_validator("inventory")(
        lambda value: None if value is None else _check_inventory(value)
    )


class HeartbeatPublic(StrictModel):
    device_id: uuid.UUID
    name: str
    heartbeat_seconds: int
    server_time: datetime
    server_epoch: int = Field(
        description="Server time in Unix seconds; the clock for signed requests."
    )
    token: str | None = Field(
        default=None,
        description="New token after a rotation; use it from the next request on.",
    )
    command_key: str | None = Field(
        default=None,
        description=(
            "New key (64 hex characters) for signed server requests; replaces "
            "the stored one."
        ),
    )


class DeviceJobPoll(StrictModel):
    wait_s: int = Field(
        default=20, ge=0, le=25, description="Seconds to wait for a job (long poll)."
    )


class DeviceJobPublic(StrictModel):
    id: uuid.UUID
    action: str
    params: dict[str, Any]


class DeviceJobResult(StrictModel):
    ok: bool
    result: dict[str, Any] = Field(default_factory=dict)
    error: str | None = Field(default=None, max_length=512)


# Firmware updates --------------------------------------------------------


class DeviceFirmwarePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True, **STRICT_RESPONSE_SCHEMA)

    id: uuid.UUID
    kind: str
    version: str
    chip: str
    board: str | None
    filename: str
    size: int
    sha256: str
    notes: str | None
    uploaded_by: str | None
    created_at: datetime


class FirmwareUpdateRequest(StrictModel):
    firmware_id: uuid.UUID


class FirmwareUpdateStatus(StrictModel):
    """The device's last over-the-air update."""

    firmware_id: uuid.UUID | None
    version: str
    state: Literal["sent", "done", "failed"]
    error: str | None = None
    requested_at: datetime
    finished_at: datetime | None = None
    requested_by: str | None = None


# Admin side ----------------------------------------------------------------


class PairingClaim(StrictModel):
    code: str = Field(pattern=r"^\d{6}$", description="Code shown on the device.")
    name: str = Field(min_length=1, max_length=128)
    pin: str = Field(
        pattern=PIN_PATTERN,
        description="4-8 digits; unlocks the settings on the device's local page.",
    )

    _name = field_validator("name")(_strip_name)


class DevicePin(StrictModel):
    pin: str = Field(
        pattern=PIN_PATTERN,
        description="4-8 digits; unlocks the settings on the device's local page.",
    )


class DeviceUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    enabled: bool | None = None

    _name = field_validator("name")(_strip_name)


class DevicePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True, **STRICT_RESPONSE_SCHEMA)

    id: uuid.UUID
    name: str
    kind: str
    enabled: bool
    firmware: str | None
    last_ip: str | None
    status: dict[str, Any]
    last_seen_at: datetime | None
    created_at: datetime
    rotation_requested_at: datetime | None
    inventory: dict[str, Any]
    inventory_at: datetime | None
    token_hash: str | None = Field(default=None, exclude=True)
    firmware_update: dict[str, Any] = Field(default_factory=dict, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def chip(self) -> str | None:
        """ESP-IDF target (e.g. `esp32s3`) derived from the inventory."""
        from app.modules.devices.firmware import device_chip

        return device_chip(self.inventory)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def update(self) -> FirmwareUpdateStatus | None:
        """Last firmware update; `sent` turns into `failed` after the timeout."""
        from app.modules.devices.firmware import update_status

        return update_status(self.firmware_update)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_token(self) -> bool:
        """False until the device fetched its token after the code was entered."""
        return self.token_hash is not None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def online(self) -> bool:
        if not self.enabled or self.last_seen_at is None:
            return False
        seen = self.last_seen_at
        if seen.tzinfo is None:  # SQLite returns naive datetimes
            seen = seen.replace(tzinfo=UTC)
        limit = timedelta(seconds=get_settings().offline_after_seconds)
        return seen > datetime.now(UTC) - limit


class RegistryFirmwareFile(StrictModel):
    name: str
    size: int | None
    firmware_id: uuid.UUID | None = Field(
        description="The imported image, or null when it is not here yet."
    )


class RegistryFirmwareRelease(StrictModel):
    version: str
    created_at: datetime | None
    url: str | None
    files: list[RegistryFirmwareFile]


class RegistryFirmware(StrictModel):
    """Versions of the firmware package in the registry (newest first)."""

    source: str
    package: str
    releases: list[RegistryFirmwareRelease]


class RegistryImport(StrictModel):
    version: str = Field(min_length=1, max_length=64)


class RegistryImportSkipped(StrictModel):
    name: str
    reason: str


class RegistryImportResult(StrictModel):
    created: list[DeviceFirmwarePublic]
    skipped: list[RegistryImportSkipped]

"""Paired devices and open pairing requests."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Uuid
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class Device(ORMModel, table=True):
    __tablename__ = "device"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=128)
    kind: str = Field(default="station", max_length=32)
    enabled: bool = True
    # SHA-256 of the token secret; None until the device fetched its first token.
    token_hash: str | None = Field(default=None, max_length=64)
    # Rotation: the admin asks for a new token, the next heartbeat hands it out
    # (only its hash is kept); the old one stays valid until the new one is used.
    rotation_requested_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    next_token_hash: str | None = Field(default=None, max_length=64)
    # Key for signed requests from the server to the device (HMAC-SHA256),
    # Fernet-encrypted with DB_ENC_KEY; handed out in a heartbeat reply.
    command_key: str | None = Field(default=None, max_length=512)
    firmware: str | None = Field(default=None, max_length=64)
    last_ip: str | None = Field(default=None, max_length=45)
    # Last heartbeat details (rssi, uptime); small and device-defined.
    status: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    # Hardware and software the device reported (firmware, chip, reader, ...);
    # flexible keys, replaced as a whole when the device sends a new one.
    inventory: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    inventory_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    # Last over-the-air update (firmware.py): firmware_id, version, state
    # (sent/done/failed), error, requested_at, finished_at, requested_by.
    firmware_update: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    last_seen_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class DevicePairing(ORMModel, table=True):
    __tablename__ = "device_pairing"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # SHA-256 of the 6-digit code. Not a protection for the code itself (it is
    # short-lived and shown on the display), only a lookup key.
    code_hash: str = Field(max_length=64, index=True)
    # SHA-256 of the secret only the requesting device knows; needed to poll.
    secret_hash: str = Field(max_length=64)
    kind: str = Field(default="station", max_length=32)
    firmware: str | None = Field(default=None, max_length=64)
    request_ip: str | None = Field(default=None, max_length=45)
    # PBKDF2 of the local page PIN the admin entered (hex); handed to the
    # device with its token. The PIN itself is not stored.
    pin_salt: str | None = Field(default=None, max_length=64)
    pin_hash: str | None = Field(default=None, max_length=64)
    # Set when an admin entered the code.
    device_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(Uuid, ForeignKey("device.id", ondelete="CASCADE")),
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True)
    )


class DeviceFirmware(ORMModel, table=True):
    """An uploaded firmware image for over-the-air updates.

    The content lives in the blob store (namespace `device-firmware`) under
    its SHA-256; chip and version are read from the image on upload.
    """

    __tablename__ = "device_firmware"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    kind: str = Field(default="station", max_length=32)
    version: str = Field(max_length=64)
    # ESP-IDF target from the image header, e.g. "esp32s3".
    chip: str = Field(max_length=32)
    # ARDUINO_BOARD from the firmware marker, if the image has one.
    board: str | None = Field(default=None, max_length=64)
    filename: str = Field(max_length=255)
    size: int
    sha256: str = Field(max_length=64, index=True)
    notes: str | None = Field(default=None, max_length=500)
    uploaded_by: str | None = Field(default=None, max_length=255)
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class DeviceJob(ORMModel, table=True):
    """A request for a device (e.g. read or write an NFC tag).

    The API waits for the result while the device fetches jobs with a long
    poll; jobs nobody picked up in time expire.
    """

    __tablename__ = "device_job"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    device_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("device.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    action: str = Field(max_length=32)
    params: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    # pending -> running -> done | failed; pending/running -> expired.
    status: str = Field(default="pending", max_length=16)
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    error: str | None = Field(default=None, max_length=512)
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True)
    )
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )

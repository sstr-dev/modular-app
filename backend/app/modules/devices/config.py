"""Env-only settings for device pairing and heartbeats."""

from functools import lru_cache

from pydantic import Field

from app.core.config import ModuleSettings


class DevicesSettings(ModuleSettings):
    # How often devices report; the list shows a device as offline after
    # DEVICE_OFFLINE_AFTER_HEARTBEATS missed reports.
    DEVICE_HEARTBEAT_SECONDS: int = Field(default=60, ge=10, le=3600)
    DEVICE_OFFLINE_AFTER_HEARTBEATS: int = Field(default=3, ge=1, le=20)
    # Lifetime of a pairing code and how often a device asks for its token.
    DEVICE_PAIRING_MINUTES: int = Field(default=10, ge=1, le=60)
    DEVICE_PAIRING_POLL_SECONDS: int = Field(default=3, ge=1, le=60)
    # Open pairing requests at once (unauthenticated endpoint, keeps the table small).
    DEVICE_MAX_PENDING_PAIRINGS: int = Field(default=20, ge=1, le=1000)
    # Firmware images for over-the-air updates (one OTA slot of a 16 MB
    # ESP32-S3 holds 6.25 MB).
    DEVICE_FIRMWARE_MAX_BYTES: int = Field(
        default=8 * 1024 * 1024, ge=64 * 1024, le=64 * 1024 * 1024
    )
    # An update that did not report back (new version or error) within this
    # time is shown as failed.
    DEVICE_UPDATE_TIMEOUT_MINUTES: int = Field(default=10, ge=1, le=120)

    @property
    def offline_after_seconds(self) -> int:
        return self.DEVICE_HEARTBEAT_SECONDS * self.DEVICE_OFFLINE_AFTER_HEARTBEATS


@lru_cache
def get_settings() -> DevicesSettings:
    return DevicesSettings()

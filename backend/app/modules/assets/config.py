"""Asset settings (environment only)."""

from functools import lru_cache

from pydantic import Field

from app.core.config import ModuleSettings


class AssetSettings(ModuleSettings):
    # Largest accepted image upload; the browser downsizes photos before upload.
    ASSET_IMAGE_MAX_BYTES: int = Field(default=10 * 1024 * 1024, ge=64 * 1024)
    # Largest image loaded from a web address (before the browser downsizes it).
    ASSET_IMAGE_FETCH_MAX_BYTES: int = Field(default=25 * 1024 * 1024, ge=64 * 1024)
    # Largest accepted document upload (invoices, manuals, ...).
    ASSET_DOCUMENT_MAX_BYTES: int = Field(default=50 * 1024 * 1024, ge=64 * 1024)
    # Days before license expiry, contract notice/end and warranty end when
    # the reminder notification is sent (once per date).
    ASSET_REMINDER_DAYS: int = Field(default=30, ge=1, le=365)


@lru_cache
def get_settings() -> AssetSettings:
    return AssetSettings()

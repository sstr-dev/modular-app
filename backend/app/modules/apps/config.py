"""Filesystem settings for installed browser applications."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field

from app.core.config import ModuleSettings


class AppsSettings(ModuleSettings):
    APP_LAUNCH_TTL_SECONDS: int = Field(default=900, ge=60, le=3600)
    # Installed browser-app files and rollback versions;
    # catalog and state use DATABASE_URL.
    MAX_ARCHIVE_BYTES: int = Field(default=100 * 1024 * 1024, gt=0)
    MAX_EXTRACTED_BYTES: int = Field(default=500 * 1024 * 1024, gt=0)
    MAX_ARCHIVE_FILES: int = Field(default=10000, gt=0)
    WEBAPPS_ROOT: Path = Field(
        default=Path("./data/webapps"),
        description=(
            "Root directory for installed browser apps and rollback versions. "
            "Relative paths are resolved against the backend process working directory."
        ),
    )


@lru_cache
def get_settings() -> AppsSettings:
    return AppsSettings()

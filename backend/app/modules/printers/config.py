"""Printer module settings."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator

from app.core.config import ModuleSettings


class PrinterSettings(ModuleSettings):
    # Relative paths resolve against the API working directory (backend/).
    PRINT_FILES_DIR: Path = Path("../data/print-files")
    PRINT_FILE_MAX_BYTES: int = Field(default=512 * 1024 * 1024, ge=1024)
    # Base URL agents use to download print files, e.g. http://192.168.1.10:8000.
    # Defaults to the URL of the request that sent the file.
    PRINT_FILES_PUBLIC_URL: str | None = None
    # Spoolman base URL, e.g. http://spoolman:7912; unset disables the integration.
    SPOOLMAN_URL: str | None = None
    SPOOLMAN_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)
    # How long a send-to-printer request waits for the agent.
    PRINT_SEND_TIMEOUT_SECONDS: int = Field(default=300, ge=10, le=3600)

    @field_validator("PRINT_FILES_PUBLIC_URL", "SPOOLMAN_URL")
    @classmethod
    def http_url(cls, value: str | None) -> str | None:
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("Use an HTTP(S) URL")
        return value.rstrip("/") if value else value


@lru_cache
def get_settings() -> PrinterSettings:
    return PrinterSettings()

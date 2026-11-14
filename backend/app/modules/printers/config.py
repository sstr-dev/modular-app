"""Printer module settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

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
    # FilaMan base URL, e.g. http://filaman:8000, and a user API key
    # (Profile -> API keys; needs spool read and consumption permissions).
    FILAMAN_URL: str | None = None
    FILAMAN_API_KEY: SecretStr | None = None
    FILAMAN_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)
    # Spool inventory receiving filament usage. Unset picks the only configured
    # one; required when both SPOOLMAN_URL and FILAMAN_URL are set.
    SPOOL_INVENTORY: Literal["spoolman", "filaman"] | None = None
    # Home Assistant for smart-plug energy per printer, e.g. http://homeassistant:8123,
    # with a long-lived access token (Profile -> Security). Unset disables it.
    HOMEASSISTANT_URL: str | None = None
    HOMEASSISTANT_TOKEN: SecretStr | None = None
    HOMEASSISTANT_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)
    # How long a send-to-printer request waits for the agent.
    PRINT_SEND_TIMEOUT_SECONDS: int = Field(default=300, ge=10, le=3600)

    @field_validator(
        "PRINT_FILES_PUBLIC_URL", "SPOOLMAN_URL", "FILAMAN_URL", "HOMEASSISTANT_URL"
    )
    @classmethod
    def http_url(cls, value: str | None) -> str | None:
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("Use an HTTP(S) URL")
        return value.rstrip("/") if value else value

    @model_validator(mode="after")
    def inventory_choice(self):
        if self.SPOOL_INVENTORY is None and self.SPOOLMAN_URL and self.FILAMAN_URL:
            raise ValueError(
                "Set SPOOL_INVENTORY when both SPOOLMAN_URL and FILAMAN_URL are set"
            )
        if self.FILAMAN_URL and not self.FILAMAN_API_KEY:
            raise ValueError("FILAMAN_URL requires FILAMAN_API_KEY")
        if self.HOMEASSISTANT_URL and not self.HOMEASSISTANT_TOKEN:
            raise ValueError("HOMEASSISTANT_URL requires HOMEASSISTANT_TOKEN")
        return self

    @property
    def spool_inventory(self) -> str | None:
        """Active inventory provider, or None when no inventory is configured."""
        if self.SPOOL_INVENTORY == "spoolman":
            return "spoolman" if self.SPOOLMAN_URL else None
        if self.SPOOL_INVENTORY == "filaman":
            return "filaman" if self.FILAMAN_URL else None
        if self.SPOOLMAN_URL:
            return "spoolman"
        return "filaman" if self.FILAMAN_URL else None


@lru_cache
def get_settings() -> PrinterSettings:
    return PrinterSettings()

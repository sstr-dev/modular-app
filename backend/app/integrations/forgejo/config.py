"""Forgejo package registry environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings, http_url


class ForgejoSettings(ModuleSettings):
    # e.g. https://git.example.com with the owner of the package (user or
    # organization). The token is needed only for private packages
    # (scope read:package). Unset FORGEJO_URL disables the integration.
    FORGEJO_URL: str | None = None
    FORGEJO_OWNER: str | None = None
    FORGEJO_FIRMWARE_PACKAGE: str = "station-firmware"
    FORGEJO_TOKEN: SecretStr | None = None
    FORGEJO_TIMEOUT_SECONDS: float = Field(default=30, gt=0, le=300)

    _urls = field_validator("FORGEJO_URL")(http_url)


@lru_cache
def get_settings() -> ForgejoSettings:
    return ForgejoSettings()

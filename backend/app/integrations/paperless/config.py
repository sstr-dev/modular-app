"""Paperless-ngx environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings, http_url


class PaperlessSettings(ModuleSettings):
    # e.g. http://paperless:8000 with an API token (Profile -> API auth token).
    # Unset disables the integration. PAPERLESS_PUBLIC_URL for browser links.
    PAPERLESS_URL: str | None = None
    PAPERLESS_PUBLIC_URL: str | None = None
    PAPERLESS_TOKEN: SecretStr | None = None
    PAPERLESS_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)

    _urls = field_validator("PAPERLESS_URL", "PAPERLESS_PUBLIC_URL")(http_url)


@lru_cache
def get_settings() -> PaperlessSettings:
    return PaperlessSettings()

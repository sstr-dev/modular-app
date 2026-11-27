"""Home Assistant environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings, http_url


class HomeAssistantSettings(ModuleSettings):
    # e.g. http://homeassistant:8123, with a long-lived access token
    # (Profile -> Security). Unset disables the integration.
    HOMEASSISTANT_URL: str | None = None
    HOMEASSISTANT_TOKEN: SecretStr | None = None
    HOMEASSISTANT_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)

    _url = field_validator("HOMEASSISTANT_URL")(http_url)


@lru_cache
def get_settings() -> HomeAssistantSettings:
    return HomeAssistantSettings()

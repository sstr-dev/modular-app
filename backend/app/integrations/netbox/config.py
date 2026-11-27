"""NetBox environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings, http_url


class NetBoxSettings(ModuleSettings):
    # e.g. http://netbox:8080 with an API token (read access to DCIM and
    # virtualization). Unset disables the integration. NETBOX_PUBLIC_URL for
    # browser links.
    NETBOX_URL: str | None = None
    NETBOX_PUBLIC_URL: str | None = None
    NETBOX_TOKEN: SecretStr | None = None
    NETBOX_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)

    _urls = field_validator("NETBOX_URL", "NETBOX_PUBLIC_URL")(http_url)


@lru_cache
def get_settings() -> NetBoxSettings:
    return NetBoxSettings()

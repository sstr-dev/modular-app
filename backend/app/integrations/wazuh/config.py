"""Wazuh environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings, http_url


class WazuhSettings(ModuleSettings):
    # Server API, e.g. https://wazuh:55000, with a read-only API user
    # (agent:read, group:read, manager:read). Unset disables the integration.
    WAZUH_URL: str | None = None
    WAZUH_USER: str | None = None
    WAZUH_PASSWORD: SecretStr | None = None
    # Indexer, e.g. https://wazuh-indexer:9200, with a user that may read
    # wazuh-states-inventory-* and wazuh-states-vulnerabilities-*.
    WAZUH_INDEXER_URL: str | None = None
    WAZUH_INDEXER_USER: str | None = None
    WAZUH_INDEXER_PASSWORD: SecretStr | None = None
    # Dashboard address for links in the browser.
    WAZUH_DASHBOARD_URL: str | None = None
    # Certificate check; a CA file (PEM, path inside the backend container)
    # for a self-signed certificate.
    WAZUH_VERIFY_TLS: bool = True
    WAZUH_CA_FILE: str | None = None
    WAZUH_TIMEOUT_SECONDS: float = Field(default=10, gt=0, le=120)

    _urls = field_validator("WAZUH_URL", "WAZUH_INDEXER_URL", "WAZUH_DASHBOARD_URL")(
        http_url
    )


@lru_cache
def get_settings() -> WazuhSettings:
    return WazuhSettings()

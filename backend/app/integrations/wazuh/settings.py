"""Wazuh connection on the settings page (env variables win)."""

from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import http_url
from app.core.exceptions import DomainError
from app.integrations.settings import URL
from app.integrations.wazuh.config import get_settings
from app.modules.app_settings import sections


class WazuhConfig(BaseModel):
    url: str | None = Field(
        default=None,
        title="API URL",
        description="Wazuh server API, e.g. https://wazuh:55000",
        json_schema_extra=URL,
    )
    user: str | None = Field(
        default=None,
        title="API user",
        description="Read-only: agent:read, group:read, manager:read.",
        max_length=128,
    )
    password: SecretStr | None = Field(default=None, title="API password")
    indexer_url: str | None = Field(
        default=None,
        title="Indexer URL",
        description="e.g. https://wazuh-indexer:9200; inventory and "
        "vulnerabilities are read from here.",
        json_schema_extra=URL,
    )
    indexer_user: str | None = Field(
        default=None,
        title="Indexer user",
        description="May read wazuh-states-inventory-* and "
        "wazuh-states-vulnerabilities-*.",
        max_length=128,
    )
    indexer_password: SecretStr | None = Field(default=None, title="Indexer password")
    dashboard_url: str | None = Field(
        default=None,
        title="Dashboard URL",
        description="For links to agents in the browser.",
        json_schema_extra=URL,
    )
    verify_tls: bool = Field(
        default=True,
        title="Check certificates",
        description="Turn off only for a self-signed certificate without CA file.",
    )
    ca_file: str | None = Field(
        default=None,
        title="CA file",
        description="PEM file inside the backend container, e.g. the Wazuh "
        "root-ca.pem, for a self-signed certificate.",
        max_length=512,
    )
    timeout_seconds: float = Field(default=10, gt=0, le=120, title="Timeout (seconds)")

    _urls = field_validator("url", "indexer_url", "dashboard_url")(http_url)


def _check(config: WazuhConfig) -> None:
    if config.url and not (config.user and config.password):
        raise ValueError("The Wazuh API URL requires a user and a password")
    if config.indexer_url and not (config.indexer_user and config.indexer_password):
        raise ValueError("The indexer URL requires a user and a password")
    if config.indexer_url and not config.url:
        raise ValueError("Set the API URL too; agents are read from the API")


async def _test(config: WazuhConfig, _user: str) -> str:
    from app.integrations.wazuh.api import client_for  # noqa: PLC0415

    wazuh = client_for(config)
    if wazuh is None:
        raise DomainError(status_code=409, detail="Wazuh is not configured")
    return await wazuh.check()


WAZUH = sections.register(
    sections.Section(
        key="wazuh",
        label="Wazuh",
        description="Agents, hardware and software inventory and "
        "vulnerabilities from Wazuh (read-only), for assets.",
        model=WazuhConfig,
        env=get_settings,
        env_names={
            "url": "WAZUH_URL",
            "user": "WAZUH_USER",
            "password": "WAZUH_PASSWORD",
            "indexer_url": "WAZUH_INDEXER_URL",
            "indexer_user": "WAZUH_INDEXER_USER",
            "indexer_password": "WAZUH_INDEXER_PASSWORD",
            "dashboard_url": "WAZUH_DASHBOARD_URL",
            "verify_tls": "WAZUH_VERIFY_TLS",
            "ca_file": "WAZUH_CA_FILE",
            "timeout_seconds": "WAZUH_TIMEOUT_SECONDS",
        },
        order=50,
        groups={
            "url": "Server API",
            "user": "Server API",
            "password": "Server API",
            "indexer_url": "Indexer",
            "indexer_user": "Indexer",
            "indexer_password": "Indexer",
            "dashboard_url": "Connection",
            "verify_tls": "Connection",
            "ca_file": "Connection",
            "timeout_seconds": "Connection",
        },
        check=_check,
        test=_test,
    )
)


async def wazuh_config(session: AsyncSession | None = None) -> WazuhConfig:
    return await sections.resolve(WAZUH, session)

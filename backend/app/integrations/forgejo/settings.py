"""Forgejo package registry on the settings page (env variables win)."""

from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import http_url
from app.core.exceptions import DomainError
from app.integrations.forgejo.config import get_settings
from app.integrations.settings import URL
from app.modules.app_settings import sections

NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$"


class ForgejoConfig(BaseModel):
    url: str | None = Field(default=None, title="URL", json_schema_extra=URL)
    owner: str | None = Field(
        default=None,
        title="Owner",
        description="User or organization the package belongs to.",
        pattern=NAME,
    )
    firmware_package: str = Field(
        default="station-firmware",
        title="Firmware package",
        description="Generic package with the station images (built by CI).",
        pattern=NAME,
    )
    token: SecretStr | None = Field(
        default=None,
        title="Access token",
        description="Only for private packages (scope read:package).",
    )
    timeout_seconds: float = Field(default=30, gt=0, le=300, title="Timeout (seconds)")

    _urls = field_validator("url")(http_url)


def _check(config: ForgejoConfig) -> None:
    if config.url and not config.owner:
        raise ValueError("The Forgejo URL requires the package owner")


async def _test(config: ForgejoConfig, _user: str) -> str:
    from app.integrations.forgejo.api import client_for  # noqa: PLC0415

    forgejo = client_for(config)
    if forgejo is None:
        raise DomainError(status_code=409, detail="Forgejo is not configured")
    releases = await forgejo.releases(5)
    if not releases:
        return f"Connected; no versions of {forgejo.package} yet"
    return (
        f"Connected; latest {forgejo.package} {releases[0].version} "
        f"({len(releases[0].files)} files)"
    )


FORGEJO = sections.register(
    sections.Section(
        key="forgejo",
        label="Forgejo packages",
        description="Firmware images that CI publishes to the Forgejo package "
        "registry, imported under Administration → Devices → Firmware.",
        model=ForgejoConfig,
        env=get_settings,
        env_names={
            "url": "FORGEJO_URL",
            "owner": "FORGEJO_OWNER",
            "firmware_package": "FORGEJO_FIRMWARE_PACKAGE",
            "token": "FORGEJO_TOKEN",
            "timeout_seconds": "FORGEJO_TIMEOUT_SECONDS",
        },
        order=60,
        check=_check,
        test=_test,
    )
)


async def forgejo_config(session: AsyncSession | None = None) -> ForgejoConfig:
    return await sections.resolve(FORGEJO, session)

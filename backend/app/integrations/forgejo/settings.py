"""Forgejo package registry on the settings page (env variables win)."""

import re
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import http_url
from app.core.exceptions import DomainError
from app.integrations.forgejo.config import get_settings
from app.integrations.settings import URL
from app.modules.app_settings import sections

# Catalog index file in the plugin repository (format version 1).
CATALOG_INDEX = "index-v1.json"
DEFAULT_PLUGIN_REPOSITORY = "modular-app-plugins"
NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$"
# Branch or tag name (sent only as the encoded ?ref= query parameter).
REF = r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$"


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
    plugin_catalog: bool = Field(
        default=True,
        title="Default plugin catalog",
        description="List the plugins of the plugin repository under "
        "Administration → Plugins.",
    )
    plugin_repository_url: str | None = Field(
        default=None,
        title="Plugin repository URL",
        description="Repository with the catalog index (index-v1.json), e.g. "
        "https://git.example.com/owner/modular-app-plugins. Empty: "
        f"{DEFAULT_PLUGIN_REPOSITORY} of the owner above. The access token is "
        "sent only to the Forgejo URL above.",
        max_length=500,
        json_schema_extra=URL,
    )
    plugin_ref: str = Field(
        default="main",
        title="Plugin catalog branch",
        description="Branch or tag the catalog index is read from.",
        pattern=REF,
    )
    token: SecretStr | None = Field(
        default=None,
        title="Access token",
        description="Only for private packages (scope read:package) and a "
        "private plugin repository (read:repository).",
    )
    timeout_seconds: float = Field(default=30, gt=0, le=300, title="Timeout (seconds)")

    _urls = field_validator("url")(http_url)

    @field_validator("plugin_repository_url")
    @classmethod
    def _repository_url(cls, value: str | None) -> str | None:
        value = http_url(value)
        if value:
            split_repository_url(value)
        return value


def split_repository_url(url: str) -> tuple[str, str, str]:
    """https://host[/prefix]/owner/repo[.git] → (https://host[/prefix], owner, repo)."""
    parts = urlsplit(url.rstrip("/"))
    segments = parts.path.split("/")
    if parts.query or parts.fragment or len(segments) < 3:
        raise ValueError("Use the repository URL, e.g. https://host/owner/repository")
    owner, repository = segments[-2], segments[-1].removesuffix(".git")
    if not (re.fullmatch(NAME, owner) and re.fullmatch(NAME, repository)):
        raise ValueError("Use the repository URL, e.g. https://host/owner/repository")
    base = f"{parts.scheme}://{parts.netloc}{'/'.join(segments[:-2])}"
    return base, owner, repository


def same_origin(first: str, second: str) -> bool:
    a, b = urlsplit(first), urlsplit(second)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


def _check(config: ForgejoConfig) -> None:
    if config.url and not config.owner:
        raise ValueError("The Forgejo URL requires the package owner")


async def _test(config: ForgejoConfig, _user: str) -> str:
    from app.integrations.forgejo.api import (  # noqa: PLC0415
        client_for,
        plugin_catalog_client,
    )

    forgejo = client_for(config)
    if forgejo is None:
        raise DomainError(status_code=409, detail="Forgejo is not configured")
    releases = await forgejo.releases(5)
    if not releases:
        result = f"Connected; no versions of {forgejo.package} yet"
    else:
        result = (
            f"Connected; latest {forgejo.package} {releases[0].version} "
            f"({len(releases[0].files)} files)"
        )
    catalog = plugin_catalog_client(config)
    if catalog is not None:
        # Only reachability: the plugins module validates the index format.
        plugins, repository = catalog
        name = f"{plugins.owner}/{repository}"
        try:
            await plugins.repository_file(
                repository, CATALOG_INDEX, config.plugin_ref, 1 << 20
            )
        except DomainError as exc:
            if exc.status_code != 404:
                raise
            result += f"; no {CATALOG_INDEX} in {name} at {config.plugin_ref}"
        else:
            result += f"; plugin catalog {name} found"
    return result


FORGEJO = sections.register(
    sections.Section(
        key="forgejo",
        label="Forgejo packages",
        description="Firmware images that CI publishes to the Forgejo package "
        "registry, imported under Administration → Devices → Firmware, and "
        "the plugin catalog under Administration → Plugins.",
        model=ForgejoConfig,
        env=get_settings,
        env_names={
            "url": "FORGEJO_URL",
            "owner": "FORGEJO_OWNER",
            "firmware_package": "FORGEJO_FIRMWARE_PACKAGE",
            "plugin_catalog": "FORGEJO_PLUGIN_CATALOG",
            "plugin_repository_url": "FORGEJO_PLUGIN_REPOSITORY_URL",
            "plugin_ref": "FORGEJO_PLUGIN_REF",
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

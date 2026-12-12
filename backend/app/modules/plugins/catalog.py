"""Plugin catalogs: the indexes of plugin repositories, and installing a listed
release with its checksum.

Sources:
- the default catalog: `FORGEJO_PLUGIN_REPOSITORY_URL`, or without it
  `modular-app-plugins` of the Forgejo owner in the Forgejo settings section;
- added catalogs (`PluginCatalogSource` rows): another Forgejo repository, a
  GitHub repository (release assets tagged `<id>-v<version>`), or an index URL
  with a file URL pattern for any web server.

The index (`index-v1.json`, format version 1) names no hosts: Forgejo release
files are generic packages of the repository owner, `<package>/<version>/<file>`;
URL catalogs fill their file URL pattern. Only plugins that are not installed
yet can be installed from here; updates are a later step.
"""

import asyncio
import hashlib
import hmac
import logging
import re
import uuid
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings, get_encryption_settings
from app.core.datetime import get_datetime_utc
from app.core.encryption import decrypt_db_secret, encrypt_db_secret
from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, request_bytes
from app.integrations.forgejo.api import Forgejo, plugin_catalog_client
from app.integrations.forgejo.settings import CATALOG_INDEX, forgejo_config
from app.integrations.github.api import GitHub
from app.integrations.github.api import client_for as github_client
from app.integrations.github.settings import github_config
from app.modules.audit import service as audit_service
from app.modules.plugins.loader import MAX_ARCHIVE_BYTES
from app.modules.plugins.models import PluginCatalogSource
from app.modules.plugins.schemas import (
    PLUGIN_ID,
    SEMVER,
    PluginCatalogSourceCreate,
    PluginCatalogSourceUpdate,
)
from app.modules.plugins.service import PluginManager

logger = logging.getLogger(__name__)
MAX_INDEX_BYTES = 1 << 20
TIMEOUT_SECONDS = 30.0
DEFAULT = "default"
Version = Annotated[str, StringConstraints(pattern=SEMVER)]
Compatibility = Literal["compatible", "incompatible", "unknown"]


class CatalogRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Version
    file: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}-[0-9.]+\.zip$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0, le=MAX_ARCHIVE_BYTES)
    min_app_version: Version


class CatalogEntry(BaseModel):
    # Unknown fields are ignored: newer catalogs may add optional ones.
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    license: str | None = Field(default=None, max_length=100)
    homepage: str | None = Field(default=None, max_length=500)
    package: str = Field(pattern=r"^plugin-[a-z][a-z0-9_-]{0,63}$")
    releases: list[CatalogRelease] = Field(min_length=1)  # newest first


class CatalogIndex(BaseModel):
    schema_: Literal[1] = Field(alias="schema")
    plugins: dict[Annotated[str, StringConstraints(pattern=PLUGIN_ID)], CatalogEntry]


def parse_version(value: str) -> tuple[int, int, int] | None:
    """X.Y.Z as numbers; None for other forms ("dev", "main-<sha>")."""
    if not re.fullmatch(SEMVER, value):
        return None
    major, minor, patch = (int(part) for part in value.split("."))
    return major, minor, patch


def compatibility(min_app_version: str, app_version: str) -> Compatibility:
    """Only release versions (X.Y.Z) of the application can be compared."""
    current = parse_version(app_version)
    required = parse_version(min_app_version)
    if current is None or required is None:
        return "unknown"
    return "compatible" if current >= required else "incompatible"


class Source:
    """One catalog: where its index and release files come from."""

    def __init__(
        self,
        key: str,
        name: str,
        *,
        forgejo: Forgejo | None = None,
        github: GitHub | None = None,
        owner: str = "",
        repository: str = "",
        ref: str = "main",
        index_url: str = "",
        file_url: str = "",
        token: str | None = None,
    ):
        self.key = key
        self.name = name
        self.kind: Literal["forgejo", "github", "url"] = (
            "forgejo" if forgejo else "github" if github else "url"
        )
        self.forgejo = forgejo
        self.github = github
        self.owner = owner
        self.repository = repository
        self.ref = ref
        self.index_url = index_url
        self.file_url = file_url
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.label = f"Plugin catalog {name}"

    @property
    def location(self) -> str:
        if self.forgejo:
            return f"{self.forgejo.owner}/{self.repository}@{self.ref}"
        if self.github:
            return f"github.com/{self.owner}/{self.repository}@{self.ref}"
        return self.index_url

    async def _index_bytes(self) -> bytes:
        if self.forgejo:
            return await self.forgejo.repository_file(
                self.repository, CATALOG_INDEX, self.ref, MAX_INDEX_BYTES
            )
        if self.github:
            return await self.github.repository_file(
                self.owner, self.repository, CATALOG_INDEX, self.ref, MAX_INDEX_BYTES
            )
        binary = await request_bytes(
            self.label,
            self.index_url,
            timeout=TIMEOUT_SECONDS,
            max_bytes=MAX_INDEX_BYTES,
            headers=self.headers,
        )
        return binary.content

    async def index(self) -> CatalogIndex:
        data = await self._index_bytes()
        try:
            return CatalogIndex.model_validate_json(data)
        except ValidationError as exc:
            # Field details go to the log; the index is not the caller's input.
            logger.warning(
                "Plugin catalog %s rejected: %s",
                self.key,
                [(error["loc"], error["msg"]) for error in exc.errors()],
            )
            raise IntegrationError(
                f"{self.label}: {CATALOG_INDEX} has an unsupported format "
                f"({exc.error_count()} error(s))",
                may_have_arrived=False,
            ) from exc

    async def release_file(
        self, plugin_id: str, entry: CatalogEntry, release: CatalogRelease
    ) -> bytes:
        if self.forgejo:
            binary = await self.forgejo.download(
                release.version, release.file, release.size, entry.package
            )
        elif self.github:
            # One release per plugin version: tag <id>-v<version>.
            return await self.github.release_asset(
                self.owner,
                self.repository,
                f"{plugin_id}-v{release.version}",
                release.file,
                release.size,
            )
        else:
            values = {
                "id": plugin_id,
                "package": entry.package,
                "version": release.version,
                "file": release.file,
            }
            binary = await request_bytes(
                self.label,
                self.file_url.format_map(
                    {key: quote(value, safe="") for key, value in values.items()}
                ),
                timeout=TIMEOUT_SECONDS,
                max_bytes=release.size,
                headers=self.headers,
            )
        return binary.content


def _token(row: PluginCatalogSource) -> str | None:
    return decrypt_db_secret(row.token) if row.token else None


def source_of(row: PluginCatalogSource, github: GitHub) -> Source:
    """`github`: the client of the GitHub settings, used without an own token."""
    key = str(row.id)
    if row.kind == "github":
        token = _token(row)
        return Source(
            key,
            row.name,
            github=GitHub(token, github.timeout) if token else github,
            owner=row.owner or "",
            repository=row.repository or "",
            ref=row.ref or "main",
        )
    if row.kind == "forgejo":
        return Source(
            key,
            row.name,
            forgejo=Forgejo(row.url, row.owner or "", "", _token(row), TIMEOUT_SECONDS),
            repository=row.repository or "",
            ref=row.ref or "main",
        )
    return Source(
        key,
        row.name,
        index_url=row.url,
        file_url=row.file_url or "",
        token=_token(row),
    )


async def sources(session: AsyncSession) -> list[Source]:
    """The default catalog (when Forgejo is set up), then enabled added ones."""
    result = []
    config = await forgejo_config(session)
    default = plugin_catalog_client(config)
    if default is not None:
        forgejo, repository = default
        result.append(
            Source(
                DEFAULT,
                "Default",
                forgejo=forgejo,
                repository=repository,
                ref=config.plugin_ref,
            )
        )
    rows = await session.exec(
        select(PluginCatalogSource)
        .where(col(PluginCatalogSource.enabled))
        .order_by(col(PluginCatalogSource.name))
    )
    github = github_client(await github_config(session))
    result.extend(source_of(row, github) for row in rows)
    return result


def _pick(
    entry: CatalogEntry, app_version: str
) -> tuple[CatalogRelease, Compatibility]:
    """The newest release that is not known to be incompatible."""
    for release in entry.releases:
        state = compatibility(release.min_app_version, app_version)
        if state != "incompatible":
            return release, state
    return entry.releases[0], "incompatible"


def _entries(
    index: CatalogIndex, manager: PluginManager, app_version: str
) -> list[dict[str, Any]]:
    plugins = []
    for plugin_id, entry in sorted(
        index.plugins.items(), key=lambda item: item[1].name.lower()
    ):
        release, state = _pick(entry, app_version)
        installed = manager.definitions.get(plugin_id)
        installed_version = installed.manifest.version if installed else None
        current = parse_version(installed_version) if installed_version else None
        offered = parse_version(release.version)
        plugins.append(
            {
                "id": plugin_id,
                "name": entry.name,
                "description": entry.description,
                "license": entry.license,
                "homepage": entry.homepage,
                "version": release.version,
                "min_app_version": release.min_app_version,
                "size": release.size,
                "compatibility": state,
                "installed_version": installed_version,
                # Informational until plugins can be updated from the catalog.
                "update_available": current is not None
                and offered is not None
                and current < offered,
            }
        )
    return plugins


async def read_catalog(session: AsyncSession, manager: PluginManager) -> dict[str, Any]:
    """All catalogs; one that cannot be read reports its error, the others list."""
    app_version = get_app_settings().APP_VERSION
    catalogs = await sources(session)
    await manager.refresh()

    async def listing(source: Source) -> dict[str, Any]:
        result: dict[str, Any] = {
            "key": source.key,
            "name": source.name,
            "kind": source.kind,
            "location": source.location,
            "error": None,
            "plugins": [],
        }
        try:
            index = await source.index()
        except DomainError as exc:
            result["error"] = exc.detail
        else:
            result["plugins"] = _entries(index, manager, app_version)
        return result

    return {
        "app_version": app_version,
        "catalogs": list(await asyncio.gather(*map(listing, catalogs))),
    }


async def install_from_catalog(
    session: AsyncSession,
    manager: PluginManager,
    catalog_key: str,
    plugin_id: str,
    version: str,
    *,
    actor: str,
    client_ip: str = "",
) -> list[Any]:
    """Install exactly the listed release of a plugin that is not installed yet."""
    source = next(
        (item for item in await sources(session) if item.key == catalog_key), None
    )
    if source is None:
        raise DomainError(status_code=404, detail="Plugin catalog not found")
    if manager.plugins_dir is None:
        raise DomainError(
            status_code=409, detail="User plugin directory is not configured"
        )
    await manager.refresh()
    if plugin_id in manager.definitions:
        raise DomainError(status_code=409, detail="Plugin already installed")
    index = await source.index()
    entry = index.plugins.get(plugin_id)
    release = (
        next((item for item in entry.releases if item.version == version), None)
        if entry
        else None
    )
    if entry is None or release is None:
        raise DomainError(status_code=404, detail="Plugin version not in the catalog")
    if (
        compatibility(release.min_app_version, get_app_settings().APP_VERSION)
        == "incompatible"
    ):
        raise DomainError(
            status_code=409,
            detail=f"Requires application version {release.min_app_version} or newer",
        )
    content = await source.release_file(plugin_id, entry, release)
    digest = hashlib.sha256(content).hexdigest()
    if len(content) != release.size or not hmac.compare_digest(digest, release.sha256):
        raise DomainError(
            status_code=502,
            detail="The downloaded plugin does not match the catalog checksum",
        )
    data = await manager.install(content, expected=(plugin_id, release.version))
    await audit_service.write_audit_log(
        session,
        username=actor,
        action="plugin.installed",
        client_ip=client_ip,
        message=f"{plugin_id} {release.version} from plugin catalog {source.name} "
        f"({source.location}, sha256 {digest[:12]})",
    )
    return data


# Added catalogs --------------------------------------------------------------


def public_source(row: PluginCatalogSource) -> dict[str, Any]:
    return {**row.model_dump(exclude={"token"}), "has_token": row.token is not None}


async def list_sources(session: AsyncSession) -> list[dict[str, Any]]:
    rows = await session.exec(
        select(PluginCatalogSource).order_by(col(PluginCatalogSource.name))
    )
    return [public_source(row) for row in rows]


def _encrypt(token: str) -> str:
    if get_encryption_settings().DB_ENC_KEY is None:
        raise DomainError(status_code=409, detail="Storing a token requires DB_ENC_KEY")
    return encrypt_db_secret(token)


def _fields(
    body: PluginCatalogSourceCreate | PluginCatalogSourceUpdate,
) -> dict[str, Any]:
    return body.model_dump(exclude={"token", "remove_token"})


async def create_source(
    session: AsyncSession, body: PluginCatalogSourceCreate, *, actor: str
) -> dict[str, Any]:
    token = body.token.get_secret_value() if body.token else None
    row = PluginCatalogSource(**_fields(body), token=_encrypt(token) if token else None)
    session.add(row)
    await audit_service.write_audit_log(
        session, actor, "plugin.catalog.create", message=f"{row.name} ({row.url})"
    )
    await session.refresh(row)
    return public_source(row)


async def _get(session: AsyncSession, source_id: uuid.UUID) -> PluginCatalogSource:
    row = await session.get(PluginCatalogSource, source_id)
    if row is None:
        raise DomainError(status_code=404, detail="Plugin catalog not found")
    return row


async def update_source(
    session: AsyncSession,
    source_id: uuid.UUID,
    body: PluginCatalogSourceUpdate,
    *,
    actor: str,
) -> dict[str, Any]:
    row = await _get(session, source_id)
    values = _fields(body)
    # A token belongs to one server: moving the catalog elsewhere drops it.
    moved = (values["kind"], values["url"]) != (row.kind, row.url)
    for key, value in values.items():
        setattr(row, key, value)
    token = body.token.get_secret_value() if body.token else None
    if token:
        row.token = _encrypt(token)
    elif body.remove_token or moved:
        row.token = None
    row.updated_at = get_datetime_utc()
    session.add(row)
    await audit_service.write_audit_log(
        session, actor, "plugin.catalog.update", message=f"{row.name} ({row.url})"
    )
    await session.refresh(row)
    return public_source(row)


async def delete_source(
    session: AsyncSession, source_id: uuid.UUID, *, actor: str
) -> None:
    row = await _get(session, source_id)
    await session.delete(row)
    await audit_service.write_audit_log(
        session, actor, "plugin.catalog.delete", message=f"{row.name} ({row.url})"
    )

"""Forgejo client (read-only): versions and files of a generic package, and
single repository files of the same owner. API: /api/v1/packages/{owner}…,
/api/v1/repos/{owner}/{repo}/raw/…, downloads: /api/packages/…"""

from datetime import datetime
from typing import Any
from urllib.parse import quote

from sqlmodel.ext.asyncio.session import AsyncSession

from app.integrations.base import Binary, request_bytes, request_json
from app.integrations.contracts import FirmwareFile, FirmwareRelease, FirmwareSource
from app.integrations.forgejo.settings import (
    DEFAULT_PLUGIN_REPOSITORY,
    ForgejoConfig,
    forgejo_config,
    same_origin,
    split_repository_url,
)

LABEL = "Forgejo"
PAGE = 50


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


class Forgejo:
    def __init__(
        self, url: str, owner: str, package: str, token: str | None, timeout: float
    ):
        self.base = url
        self.owner = owner
        self.package = package
        self.headers = {"Accept": "application/json"}
        if token:
            self.headers["Authorization"] = f"token {token}"
        self.timeout = timeout

    def _path(self, *parts: str) -> str:
        return "/".join(quote(part, safe="") for part in parts)

    async def _get(self, path: str, **params: Any) -> Any:
        return await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers=self.headers,
            params=params or None,
        )

    async def _files(self, version: str) -> list[FirmwareFile]:
        data = await self._get(
            "/api/v1/packages/"
            + self._path(self.owner, "generic", self.package, version, "files")
        )
        files = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            size = item.get("Size", item.get("size"))
            files.append(
                FirmwareFile(
                    name=str(item["name"]),
                    size=size if isinstance(size, int) else None,
                    sha256=str(item["sha256"]).lower() if item.get("sha256") else None,
                )
            )
        return files

    async def releases(self, limit: int) -> list[FirmwareRelease]:
        """Versions of the package, newest first, with their files."""
        data = await self._get(
            "/api/v1/packages/" + self._path(self.owner),
            type="generic",
            q=self.package,
            limit=PAGE,
        )
        versions = [
            item
            for item in (data if isinstance(data, list) else [])
            if isinstance(item, dict)
            and item.get("name") == self.package
            and item.get("version")
        ]
        versions.sort(
            key=lambda item: _when(item.get("created_at")) or datetime.min,
            reverse=True,
        )
        return [
            FirmwareRelease(
                version=str(item["version"]),
                created_at=_when(item.get("created_at")),
                url=item.get("html_url") or None,
                files=await self._files(str(item["version"])),
            )
            for item in versions[:limit]
        ]

    async def download(
        self, version: str, name: str, max_bytes: int, package: str | None = None
    ) -> Binary:
        """A file of the firmware package, or of another generic package."""
        return await request_bytes(
            LABEL,
            self.base
            + "/api/packages/"
            + self._path(self.owner, "generic", package or self.package, version, name),
            timeout=self.timeout,
            max_bytes=max_bytes,
            headers=self.headers,
        )

    async def repository_file(
        self, repository: str, path: str, ref: str, max_bytes: int
    ) -> bytes:
        """One file of a repository of the owner at a branch or tag."""
        binary = await request_bytes(
            LABEL,
            self.base
            + "/api/v1/repos/"
            + self._path(self.owner, repository)
            + "/raw/"
            + "/".join(quote(part, safe="") for part in path.split("/")),
            timeout=self.timeout,
            max_bytes=max_bytes,
            headers=self.headers,
            params={"ref": ref},
        )
        return binary.content


def _conforms(forgejo: Forgejo) -> FirmwareSource:
    """mypy checks here that the client fulfils its contract."""
    return forgejo


def client_for(config: ForgejoConfig) -> Forgejo | None:
    if not config.url or not config.owner:
        return None
    return Forgejo(
        config.url,
        config.owner,
        config.firmware_package,
        config.token.get_secret_value() if config.token else None,
        config.timeout_seconds,
    )


def plugin_catalog_client(config: ForgejoConfig) -> tuple[Forgejo, str] | None:
    """Client and repository of the default plugin catalog, or None when off.

    Without a repository URL: modular-app-plugins of the configured owner.
    The token goes only to the configured Forgejo URL, never to another host.
    """
    if not config.plugin_catalog:
        return None
    if not config.plugin_repository_url:
        forgejo = client_for(config)
        return (forgejo, DEFAULT_PLUGIN_REPOSITORY) if forgejo else None
    base, owner, repository = split_repository_url(config.plugin_repository_url)
    token = (
        config.token.get_secret_value()
        if config.token and config.url and same_origin(base, config.url)
        else None
    )
    forgejo = Forgejo(
        base, owner, config.firmware_package, token, config.timeout_seconds
    )
    return forgejo, repository


async def client(session: AsyncSession | None = None) -> Forgejo | None:
    """The configured client, or None when Forgejo is not set up."""
    return client_for(await forgejo_config(session))

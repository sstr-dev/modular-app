"""GitHub client (read-only): repository files and release assets.

Without a token, public files come from raw.githubusercontent.com and assets
from github.com release downloads, which use no API quota. With a token both go
through api.github.com (private repositories). Asset downloads redirect to
GitHub's download hosts; the token is never sent there.
"""

from typing import Any
from urllib.parse import quote

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.base import request_bytes, request_json
from app.integrations.github.settings import GitHubConfig, github_config

LABEL = "GitHub"
API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
WEB = "https://github.com"
DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)


def _path(*parts: str) -> str:
    return "/".join(quote(part, safe="") for part in parts)


class GitHub:
    def __init__(self, token: str | None, timeout: float):
        self.token = token
        self.timeout = timeout
        self.headers = {"X-GitHub-Api-Version": "2022-11-28"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    async def rate_limit(self) -> dict[str, Any]:
        """The core API quota (this call itself does not count)."""
        data = await request_json(
            LABEL,
            "GET",
            f"{API}/rate_limit",
            timeout=self.timeout,
            headers={**self.headers, "Accept": "application/vnd.github+json"},
        )
        core = (
            data.get("resources", {}).get("core", {}) if isinstance(data, dict) else {}
        )
        return {"limit": core.get("limit"), "remaining": core.get("remaining")}

    async def repository_file(
        self, owner: str, repository: str, path: str, ref: str, max_bytes: int
    ) -> bytes:
        """One file of a repository at a branch or tag."""
        file_path = "/".join(quote(part, safe="") for part in path.split("/"))
        if self.token:
            url = f"{API}/repos/{_path(owner, repository)}/contents/{file_path}"
            headers = {**self.headers, "Accept": "application/vnd.github.raw"}
            binary = await request_bytes(
                LABEL,
                url,
                timeout=self.timeout,
                max_bytes=max_bytes,
                headers=headers,
                params={"ref": ref},
            )
        else:
            binary = await request_bytes(
                LABEL,
                f"{RAW}/{_path(owner, repository, ref)}/{file_path}",
                timeout=self.timeout,
                max_bytes=max_bytes,
            )
        return binary.content

    async def release_asset(
        self, owner: str, repository: str, tag: str, name: str, max_bytes: int
    ) -> bytes:
        """The asset `name` of the release with `tag`."""
        if not self.token:
            url = (
                f"{WEB}/{_path(owner, repository)}/releases/download/{_path(tag, name)}"
            )
            binary = await request_bytes(
                LABEL,
                url,
                timeout=self.timeout,
                max_bytes=max_bytes,
                redirect_hosts=DOWNLOAD_HOSTS,
            )
            return binary.content
        release = await request_json(
            LABEL,
            "GET",
            f"{API}/repos/{_path(owner, repository)}/releases/tags/{_path(tag)}",
            timeout=self.timeout,
            headers={**self.headers, "Accept": "application/vnd.github+json"},
        )
        assets = release.get("assets", []) if isinstance(release, dict) else []
        asset = next(
            (
                item
                for item in assets
                if isinstance(item, dict) and item.get("name") == name
            ),
            None,
        )
        if asset is None or not isinstance(asset.get("id"), int):
            raise DomainError(status_code=404, detail=f"Not found in {LABEL}")
        binary = await request_bytes(
            LABEL,
            f"{API}/repos/{_path(owner, repository)}/releases/assets/{asset['id']}",
            timeout=self.timeout,
            max_bytes=max_bytes,
            headers={**self.headers, "Accept": "application/octet-stream"},
            redirect_hosts=DOWNLOAD_HOSTS,
        )
        return binary.content


def client_for(config: GitHubConfig, token: str | None = None) -> GitHub:
    """A client with `token`, else the configured one (GitHub needs no setup)."""
    if token is None and config.token:
        token = config.token.get_secret_value()
    return GitHub(token, config.timeout_seconds)


async def client(session: AsyncSession | None = None) -> GitHub:
    return client_for(await github_config(session))

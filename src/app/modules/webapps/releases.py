"""Download bounded release assets over HTTPS from GitHub-owned hosts."""

import fnmatch
import hashlib
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.modules.webapps.archive import MAX_ZIP_BYTES
from app.modules.webapps.catalog import CatalogEntry


def allowed_download(url: str) -> None:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or parsed.port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or not (host in ("github.com", "api.github.com") or host.endswith(".githubusercontent.com"))
    ):
        raise ValueError("Release downloads must use GitHub HTTPS hosts")


def release_info(entry: CatalogEntry) -> tuple[str, dict[str, Any]]:
    """Resolve one unambiguous asset of the latest published non-prerelease release."""
    if entry.install.type != "github-release-zip":
        raise ValueError("This entry has no release installer")
    url = f"https://api.github.com/repos/{entry.source.repo}/releases/latest"
    with (
        httpx.Client(timeout=30, follow_redirects=False) as client,
        client.stream("GET", url, headers={"Accept": "application/vnd.github+json"}) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > 4 * 1024 * 1024:
                raise ValueError("Release metadata exceeds 4 MiB")
    import json

    release = json.loads(data)
    matches = [
        asset
        for asset in release.get("assets", [])
        if fnmatch.fnmatchcase(asset.get("name", ""), entry.install.asset)
    ]
    if len(matches) != 1:
        raise ValueError("Release asset pattern must match exactly one file")
    if not isinstance(release.get("tag_name"), str):
        raise ValueError("Release has no version tag")
    return release["tag_name"], matches[0]


def download(asset: dict[str, Any], destination: Path) -> str:
    """Bound redirects and bytes and verify the published SHA-256 when available."""
    if asset.get("size", 0) > MAX_ZIP_BYTES:
        raise ValueError("Release ZIP exceeds 100 MiB")
    url = asset["browser_download_url"]
    digest = hashlib.sha256()
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        for _ in range(6):
            allowed_download(url)
            with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                written = 0
                with destination.open("xb") as output:
                    for chunk in response.iter_bytes():
                        written += len(chunk)
                        if written > MAX_ZIP_BYTES:
                            raise ValueError("Release ZIP exceeds 100 MiB")
                        digest.update(chunk)
                        output.write(chunk)
                break
        else:
            raise ValueError("Too many release download redirects")
    actual = digest.hexdigest()
    expected = asset.get("digest")
    if expected and expected != f"sha256:{actual}":
        raise ValueError("Release asset digest mismatch or unsupported digest")
    return actual

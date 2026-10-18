"""Download bounded release assets over HTTPS from GitHub-owned hosts."""

import fnmatch
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx2

from app.modules.webapps.archive import MAX_FILES, MAX_ZIP_BYTES
from app.modules.webapps.catalog import CatalogEntry, Installation, Source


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
        httpx2.Client(timeout=30, follow_redirects=False) as client,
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


def download(asset: dict[str, Any], destination: Path, max_bytes: int = MAX_ZIP_BYTES) -> str:
    """Bound redirects and bytes and verify the published SHA-256 when available."""
    if asset.get("size", 0) > max_bytes:
        raise ValueError("Download exceeds the installation size limit")
    url = asset["browser_download_url"]
    digest = hashlib.sha256()
    with httpx2.Client(timeout=60, follow_redirects=False) as client:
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
                        if written > max_bytes:
                            raise ValueError("Download exceeds the installation size limit")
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


def repository_json(repo: str, endpoint: str) -> dict[str, Any]:
    """Read bounded GitHub metadata without following redirects."""
    with (
        httpx2.Client(timeout=30, follow_redirects=False) as client,
        client.stream(
            "GET",
            f"https://api.github.com/repos/{repo}/{endpoint}",
            headers={"Accept": "application/vnd.github+json"},
        ) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > 4 * 1024 * 1024:
                raise ValueError("Repository metadata exceeds 4 MiB")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("Invalid repository metadata")
    return result


def repository_files(repo: str) -> dict[str, Any]:
    """List regular files at one immutable commit of a public repo's default branch.

    Args:
        repo: GitHub owner/name, not an arbitrary URL.

    Returns:
        Commit SHA and regular file paths/sizes. Symlinks and submodules are excluded.

    Raises:
        ValueError: Metadata is invalid, truncated or exceeds the file limit.
    """
    if not Source(repo=repo).repo:
        raise ValueError("Repository must be owner/name")
    commit = repository_json(repo, "commits/HEAD").get("sha", "")
    if not isinstance(commit, str) or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError("Repository has no valid commit")
    tree = repository_json(repo, f"git/trees/{commit}?recursive=1")
    entries = tree.get("tree", [])
    if tree.get("truncated") or len(entries) > MAX_FILES:
        raise ValueError("Repository tree is truncated or exceeds 10,000 entries")
    files = []
    for item in entries:
        if item.get("type") != "blob" or item.get("mode") not in ("100644", "100755"):
            continue
        path = item["path"]
        Installation.relative_path(path)
        files.append({"path": path, "size": item["size"]})
    return {"commit": commit, "files": sorted(files, key=lambda item: item["path"])}


def repository_info(entry: CatalogEntry) -> tuple[str, dict[str, Any]]:
    """Resolve selected files at one commit; include selection in the update identity."""
    snapshot = repository_files(entry.source.repo)
    available = {item["path"]: item for item in snapshot["files"]}
    paths = entry.install.asset.splitlines()
    if any(path not in available for path in paths):
        raise ValueError("A selected file is missing or is not a regular repository file")
    files = [available[path] for path in paths]
    if sum(item["size"] for item in files) > MAX_ZIP_BYTES:
        raise ValueError("Selected repository files exceed 100 MiB")
    selection = json.dumps([sorted(paths), entry.install.strip_dir, entry.install.entry])
    fingerprint = hashlib.sha256(selection.encode()).hexdigest()[:12]
    return f"{snapshot['commit']}-{fingerprint}", {**snapshot, "files": files}


def download_repository(entry: CatalogEntry, snapshot: dict[str, Any], target: Path) -> Path:
    """Download selected commit-pinned files, preserving paths and bounding total bytes.

    Returns:
        Directory containing index.html, ready for immutable generation staging.
        No downloaded code or build commands are executed.
    """
    target.mkdir()
    total = 0
    for item in snapshot["files"]:
        path = item["path"]
        destination = target / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = (
            f"https://raw.githubusercontent.com/{entry.source.repo}/"
            f"{snapshot['commit']}/{quote(path, safe='/')}"
        )
        download(
            {"browser_download_url": url, "size": item["size"]},
            destination,
            max_bytes=MAX_ZIP_BYTES - total,
        )
        total += destination.stat().st_size
        if total > MAX_ZIP_BYTES:
            raise ValueError("Selected repository files exceed 100 MiB")
    source = target / entry.install.strip_dir
    if not (source / "index.html").is_file():
        candidates = (
            sorted(source.glob(entry.install.entry))
            if entry.install.entry
            else sorted(source.rglob("index.html"))
        )
        candidates = [path for path in candidates if path.is_file()]
        if len(candidates) != 1:
            raise ValueError("Selected files need one index.html or an unambiguous HTML entry")
        source = candidates[0].parent
        if candidates[0].name != "index.html":
            shutil.copyfile(candidates[0], source / "index.html")
    return source

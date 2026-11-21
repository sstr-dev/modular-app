"""Bounded, commit-pinned downloads of selected public GitHub repository files."""

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx2

from app.modules.apps import resilience
from app.modules.apps.config import get_settings
from app.modules.apps.models import ApplicationRecord
from app.modules.apps.schemas import _relative_path


def metadata(repository: str, endpoint: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Repository must use owner/repository notation")
    _relative_path(repository)
    with httpx2.Client(timeout=30, follow_redirects=False) as client:
        with resilience.request(
            client,
            f"https://api.github.com/repos/{repository}/{endpoint}",
            headers={"Accept": "application/vnd.github+json"},
        ) as response:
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


def snapshot(app: ApplicationRecord) -> dict[str, Any]:
    commit = metadata(app.repository, "commits/HEAD").get("sha")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid repository commit")
    tree = metadata(app.repository, f"git/trees/{commit}?recursive=1")
    entries = tree.get("tree")
    if (
        not isinstance(entries, list)
        or tree.get("truncated")
        or len(entries) > get_settings().MAX_ARCHIVE_FILES
    ):
        raise ValueError("Repository tree is truncated or exceeds the file limit")
    available = {
        item["path"]: item
        for item in entries
        if item.get("type") == "blob" and item.get("mode") in ("100644", "100755")
    }
    paths = app.asset_pattern.splitlines()
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Select unique repository file paths")
    files: list[dict[str, Any]] = []
    for path in paths:
        if not path or not _relative_path(path) or path not in available:
            raise ValueError(
                "Selected file is missing or not a regular repository file"
            )
        item = available[path]
        size = item.get("size")
        if not isinstance(size, int) or size < 0:
            raise ValueError("Invalid repository file size")
        files.append({"path": path, "size": size})
    limit = min(get_settings().MAX_ARCHIVE_BYTES, get_settings().MAX_EXTRACTED_BYTES)
    if sum(item["size"] for item in files) > limit:
        raise ValueError("Selected files exceed the download limit")
    selection = json.dumps(
        [
            sorted(paths),
            app.strip_directory,
            app.entry_pattern,
            app.entrypoint if not app.entry_pattern else None,
        ]
    )
    fingerprint = hashlib.sha256(selection.encode()).hexdigest()[:12]
    return {"commit": commit, "files": files, "tag_name": f"{commit}-{fingerprint}"}


def download(
    app: ApplicationRecord, resolved: dict[str, Any], destination: Path
) -> None:
    """Stage selected files as a ZIP for the existing extraction/rollback pipeline."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    limit = min(get_settings().MAX_ARCHIVE_BYTES, get_settings().MAX_EXTRACTED_BYTES)
    with (
        httpx2.Client(timeout=60, follow_redirects=False) as client,
        zipfile.ZipFile(destination, "x") as archive,
    ):
        for item in resolved["files"]:
            path = item["path"]
            url = f"https://raw.githubusercontent.com/{app.repository}/{resolved['commit']}/{quote(path, safe='/')}"
            with resilience.request(client, url) as response:
                response.raise_for_status()
                size = 0
                with archive.open(path, "w") as output:
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        total += len(chunk)
                        if total > limit or size > item["size"]:
                            raise ValueError(
                                "Repository download exceeds expected size"
                            )
                        output.write(chunk)
                if size != item["size"]:
                    raise ValueError("Incomplete repository download")

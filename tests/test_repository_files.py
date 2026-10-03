"""Bounded, immutable repository-file installation without external network access."""

from pathlib import Path

import httpx2
import pytest

from app.modules.webapps import releases
from app.modules.webapps.catalog import CatalogEntry

SHA = "a" * 40


def entry(files: str = "index.html") -> CatalogEntry:
    return CatalogEntry(
        name="App",
        source={"repo": "owner/repo"},
        install={"type": "github-repo-files", "asset": files},
    )


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    requests: list[str] = []
    original_client = httpx2.Client

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(str(request.url))
        if request.url.path.endswith("/commits/HEAD"):
            return httpx2.Response(200, json={"sha": SHA})
        if "/git/trees/" in request.url.path:
            return httpx2.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": "index.html", "size": 5, "type": "blob", "mode": "100644"},
                        {"path": "assets/style.css", "size": 5, "type": "blob", "mode": "100644"},
                        {"path": "link.html", "size": 5, "type": "blob", "mode": "120000"},
                        {"path": "submodule", "type": "commit", "mode": "160000"},
                    ],
                },
            )
        assert request.url.host == "raw.githubusercontent.com"
        assert f"/{SHA}/" in request.url.path
        return httpx2.Response(200, content=b"hello")

    monkeypatch.setattr(
        releases.httpx2,
        "Client",
        lambda **kwargs: original_client(
            **kwargs,
            transport=httpx2.MockTransport(respond),
        ),
    )
    return requests


def test_selected_files_are_commit_pinned(github: list[str], tmp_path: Path) -> None:
    app = entry("index.html\nassets/style.css")
    version, snapshot = releases.repository_info(app)
    root = releases.download_repository(app, snapshot, tmp_path / "files")
    assert version.startswith(SHA)
    assert (root / "index.html").read_text() == "hello"
    assert (root / "assets/style.css").read_text() == "hello"
    assert not (root / "link.html").exists()
    assert len(github) == 4
    changed_version, _ = releases.repository_info(entry())
    assert changed_version != version


@pytest.mark.parametrize(
    "files",
    [
        "",
        "../index.html",
        "/index.html",
        "a\\b",
        "a\x00b",
        "a/../index.html",
        "index.html\nindex.html",
        "a//b",
    ],
)
def test_reject_unsafe_selection(files: str) -> None:
    with pytest.raises(ValueError):
        entry(files)


@pytest.mark.parametrize("files", ["missing.html", "link.html", "submodule"])
def test_missing_or_nonregular_selection(github: list[str], files: str) -> None:
    with pytest.raises(ValueError, match="not a regular"):
        releases.repository_info(entry(files))


def test_download_enforces_aggregate_limit(
    github: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = entry("index.html\nassets/style.css")
    _, snapshot = releases.repository_info(app)
    monkeypatch.setattr(releases, "MAX_ZIP_BYTES", 9)
    with pytest.raises(ValueError, match="size limit"):
        releases.download_repository(app, snapshot, tmp_path / "files")


def test_reject_truncated_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        releases,
        "repository_json",
        lambda repo, endpoint: (
            {"sha": SHA} if endpoint == "commits/HEAD" else {"truncated": True, "tree": []}
        ),
    )
    with pytest.raises(ValueError, match="truncated"):
        releases.repository_files("owner/repo")


def test_missing_html_entry(github: list[str], tmp_path: Path) -> None:
    app = entry("assets/style.css")
    _, snapshot = releases.repository_info(app)
    with pytest.raises(ValueError, match=r"index\.html"):
        releases.download_repository(app, snapshot, tmp_path / "files")

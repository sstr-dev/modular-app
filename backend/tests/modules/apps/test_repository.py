import json
from contextlib import contextmanager

import httpx2
import pytest
from pydantic import ValidationError

from app.modules.apps import config, repository, resilience, service
from app.modules.apps.models import ApplicationRecord
from app.modules.apps.schemas import ApplicationCreate

COMMIT = "a" * 40


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(config.get_settings(), "WEBAPPS_ROOT", tmp_path)
    return ApplicationRecord(
        id="paintport",
        name="PaintPort",
        install_method="github_repo_files",
        repository="perspektive3D/paintport",
        asset_pattern="index.html",
    )


@pytest.fixture
def github(monkeypatch):
    # Request protection has separate Redis integration tests.
    @contextmanager
    def request(client, url, **kwargs):
        with client.stream("GET", url, **kwargs) as response:
            yield response

    monkeypatch.setattr(resilience, "request", request)
    state = {
        "commit": COMMIT,
        "content": b"<h1>PaintPort</h1>",
        "mode": "100644",
        "truncated": False,
        "urls": [],
        "redirect": False,
    }

    def handler(request):
        state["urls"].append(str(request.url))
        if request.url.host == "raw.githubusercontent.com":
            if state["redirect"]:
                return httpx2.Response(
                    302, headers={"Location": "http://127.0.0.1/private"}
                )
            return httpx2.Response(200, content=state["content"])
        if request.url.path.endswith("/commits/HEAD"):
            body = {"sha": state["commit"]}
        else:
            body = {
                "truncated": state["truncated"],
                "tree": [
                    {
                        "path": "index.html",
                        "size": len(state["content"]),
                        "type": "blob",
                        "mode": state["mode"],
                    }
                ],
            }
        return httpx2.Response(200, content=json.dumps(body).encode())

    real_client = httpx2.Client
    monkeypatch.setattr(
        httpx2,
        "Client",
        lambda **kwargs: real_client(transport=httpx2.MockTransport(handler), **kwargs),
    )
    return state


def test_selected_file_download_and_extract(source, github, tmp_path):
    resolved = repository.snapshot(source)
    archive = tmp_path / "selected.zip"
    repository.download(source, resolved, archive)
    target = tmp_path / "release"
    service.extract_release(archive, target, source)
    assert (target / "index.html").read_bytes() == github["content"]
    assert (
        github["urls"][-1]
        == f"https://raw.githubusercontent.com/perspektive3D/paintport/{COMMIT}/index.html"
    )
    assert resolved["tag_name"].startswith(COMMIT)


@pytest.mark.parametrize(
    "paths",
    [
        "",
        "../index.html",
        "/index.html",
        "index.html\nindex.html",
        "index.html\n\nstyle.css",
    ],
)
def test_invalid_file_selection(paths):
    with pytest.raises(ValidationError):
        ApplicationCreate(
            id="paintport",
            name="PaintPort",
            install_method="github_repo_files",
            repository="perspektive3D/paintport",
            asset_pattern=paths,
        )


@pytest.mark.parametrize("mode", ["120000", "160000"])
def test_symlinks_and_submodules_rejected(source, github, mode):
    github["mode"] = mode
    with pytest.raises(ValueError, match="regular repository file"):
        repository.snapshot(source)


def test_truncated_tree_and_size_limit(source, github, monkeypatch):
    github["truncated"] = True
    with pytest.raises(ValueError, match="truncated"):
        repository.snapshot(source)
    github["truncated"] = False
    monkeypatch.setattr(config.get_settings(), "MAX_ARCHIVE_BYTES", 1)
    with pytest.raises(ValueError, match="download limit"):
        repository.snapshot(source)


def test_redirect_and_unexpected_size_rejected(source, github, tmp_path):
    resolved = repository.snapshot(source)
    github["redirect"] = True
    with pytest.raises(httpx2.HTTPStatusError):
        repository.download(source, resolved, tmp_path / "redirect.zip")
    github["redirect"] = False
    github["content"] += b"unexpected"
    with pytest.raises(ValueError, match="expected size"):
        repository.download(source, resolved, tmp_path / "oversized.zip")
    assert not any("127.0.0.1" in url for url in github["urls"])


@pytest.mark.anyio
async def test_install_check_update_rollback_and_failed_update(db, source, github):
    db.add(source)
    await db.commit()

    async def execute(operation):
        job = await service.create_job(db, "paintport", operation)
        await service.run_job(db, job.id)
        await db.refresh(job)
        return job

    installed = await execute("install")
    assert installed.status == "succeeded"
    app = await service.get_application(db, "paintport")
    first = app.current_generation
    assert app.version.startswith(COMMIT)
    github["commit"] = "b" * 40
    assert (await execute("check")).status == "succeeded"
    app = await service.get_application(db, "paintport")
    assert app.current_generation == first
    assert app.latest_version.startswith("b" * 40)
    assert (await execute("update")).status == "succeeded"
    assert (await execute("rollback")).status == "succeeded"
    app = await service.get_application(db, "paintport")
    assert app.current_generation == first
    github["redirect"] = True
    failed = await service.create_job(db, "paintport", "update")
    with pytest.raises(httpx2.HTTPStatusError):
        await service.run_job(db, failed.id)
    await db.refresh(failed)
    assert failed.status == "failed"
    assert not list((config.get_settings().WEBAPPS_ROOT / "incoming").iterdir())
    app = await service.get_application(db, "paintport")
    assert app.current_generation == first

import io
import stat
import zipfile
from unittest.mock import Mock

import pytest

from app.core.exceptions import DomainError
from app.modules.apps import config, service
from app.modules.apps.models import ApplicationRecord
from app.workers.celery_app import celery_app


@pytest.fixture
def upload_settings(tmp_path, monkeypatch):
    settings = config.get_settings()
    monkeypatch.setattr(settings, "WEBAPPS_ROOT", tmp_path)
    return settings


def archive_bytes(name="index.html", content="<h1>Application</h1>"):
    source = io.BytesIO()
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(name, content)
    source.seek(0)
    return source


def test_valid_upload_and_extraction(upload_settings):
    name = service.stage_upload(archive_bytes())
    staged = service.archive_path(name)
    target = upload_settings.WEBAPPS_ROOT / "extracted"
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    service.extract_release(staged, target, app)
    assert (target / "index.html").read_text() == "<h1>Application</h1>"


def test_oversized_upload_removes_partial_file(upload_settings, monkeypatch):
    monkeypatch.setattr(upload_settings, "MAX_ARCHIVE_BYTES", 8)
    with pytest.raises(DomainError) as error:
        service.stage_upload(io.BytesIO(b"x" * 9))
    assert error.value.status_code == 413
    assert list((upload_settings.WEBAPPS_ROOT / "incoming").iterdir()) == []


@pytest.mark.parametrize(
    "name",
    [
        "../escaped.html",
        "/absolute.html",
        "folder/../../escaped.html",
        "C:/escaped.html",
    ],
)
def test_archive_traversal_rejected(upload_settings, name):
    staged = service.archive_path(service.stage_upload(archive_bytes(name)))
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    with pytest.raises(ValueError, match="Unsafe archive path"):
        service.extract_release(staged, upload_settings.WEBAPPS_ROOT / "extracted", app)
    assert not (upload_settings.WEBAPPS_ROOT / "escaped.html").exists()


def test_archive_symlinks_rejected(upload_settings):
    link = zipfile.ZipInfo("index.html")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    staged = service.archive_path(
        service.stage_upload(archive_bytes(link, "../secret"))
    )
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    with pytest.raises(ValueError, match="links and special files"):
        service.extract_release(staged, upload_settings.WEBAPPS_ROOT / "extracted", app)


def test_extraction_limit(upload_settings, monkeypatch):
    monkeypatch.setattr(upload_settings, "MAX_EXTRACTED_BYTES", 4)
    staged = service.archive_path(service.stage_upload(archive_bytes()))
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    with pytest.raises(ValueError, match="extraction limits"):
        service.extract_release(staged, upload_settings.WEBAPPS_ROOT / "extracted", app)


@pytest.mark.anyio
async def test_upload_queues_job_and_cleans_conflicting_upload(
    client, db, superuser_token_headers, upload_settings, monkeypatch
):
    app = ApplicationRecord(id="sample", name="Sample", install_method="upload")
    db.add(app)
    await db.commit()
    publish = Mock()
    monkeypatch.setattr(celery_app, "send_task", publish)
    url = "/api/v1/apps/sample/upload"
    response = await client.post(
        url,
        headers=superuser_token_headers,
        files={
            "archive": (
                "../../untrusted.zip",
                archive_bytes().getvalue(),
                "application/zip",
            )
        },
    )
    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "queued"
    assert job["application_id"] == "sample"
    publish.assert_called_once()
    assert publish.call_args.kwargs["task_id"] == job["id"]
    staged = list((upload_settings.WEBAPPS_ROOT / "incoming").iterdir())
    assert len(staged) == 1
    response = await client.post(
        url,
        headers=superuser_token_headers,
        files={"archive": ("second.zip", archive_bytes().getvalue())},
    )
    assert response.status_code == 409
    assert list((upload_settings.WEBAPPS_ROOT / "incoming").iterdir()) == staged
    publish.assert_called_once()


@pytest.mark.anyio
async def test_upload_requires_management_permission(client, normal_user_token_headers):
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await client.post(
            "/api/v1/apps/sample/upload",
            headers=headers,
            files={"archive": ("test.zip", b"data")},
        )
        assert response.status_code == status

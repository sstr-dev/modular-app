"""Firmware images from the Forgejo package registry, against a fake API."""

import hashlib

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.integrations.forgejo.config import get_settings as forgejo_settings
from tests.integrations.fakes import mock_http
from tests.modules.devices.test_api import BASE
from tests.modules.devices.test_firmware import image

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]
FORGEJO = "https://git.example.com"
S3 = image(version="station 0.7.0")
WROOM = image(chip_id=0x0000, version="station 0.7.0", board="ESP32_DEV")


@pytest.fixture
def registry(monkeypatch):
    settings = forgejo_settings()
    monkeypatch.setattr(settings, "FORGEJO_URL", FORGEJO)
    monkeypatch.setattr(settings, "FORGEJO_OWNER", "acme")
    monkeypatch.setattr(settings, "FORGEJO_TOKEN", SecretStr("tok"))
    seen: list[str] = []
    files = {"station-esp32s3.bin": S3, "station-esp32.bin": WROOM}
    served = dict(files)  # what downloads return (a test may change it)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        assert request.headers["authorization"] == "token tok"
        path = request.url.path
        if path == "/api/v1/packages/acme":
            assert request.url.params["type"] == "generic"
            return httpx.Response(200, json=[
                {"name": "station-firmware", "version": "0.6.0",
                 "created_at": "2026-11-01T10:00:00Z"},
                {"name": "station-firmware", "version": "0.7.0",
                 "created_at": "2026-11-20T10:00:00Z",
                 "html_url": f"{FORGEJO}/acme/-/packages/generic/station-firmware/0.7.0"},
                {"name": "station-firmware-old", "version": "9.9.9"},
            ])  # fmt: skip
        prefix = "/api/v1/packages/acme/generic/station-firmware/"
        if path.startswith(prefix) and path.endswith("/files"):
            version = path.removeprefix(prefix).split("/")[0]
            if version == "0.6.0":
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[
                {"name": name, "Size": len(content),
                 "sha256": hashlib.sha256(content).hexdigest()}
                for name, content in files.items()
            ] + [{"name": "notes.txt", "Size": 3, "sha256": "x"}])  # fmt: skip
        download = "/api/packages/acme/generic/station-firmware/0.7.0/"
        if path.startswith(download):
            return httpx.Response(200, content=served[path.removeprefix(download)])
        return httpx.Response(404)

    mock_http(monkeypatch, handler)
    return served, seen


@pytest.mark.usefixtures("registry")
async def test_list_and_import_from_registry(client, superuser_token_headers):
    headers = superuser_token_headers
    listed = (await client.get(BASE + "/firmware/registry", headers=headers)).json()
    assert (listed["source"], listed["package"]) == ("Forgejo", "station-firmware")
    assert [item["version"] for item in listed["releases"]] == ["0.7.0", "0.6.0"]
    newest = listed["releases"][0]
    assert newest["url"].endswith("/station-firmware/0.7.0")
    # Only .bin images; none imported yet
    assert [(item["name"], item["firmware_id"]) for item in newest["files"]] == [
        ("station-esp32s3.bin", None), ("station-esp32.bin", None),
    ]  # fmt: skip

    done = await client.post(BASE + "/firmware/registry/import", headers=headers,
                             json={"version": "0.7.0"})  # fmt: skip
    assert done.status_code == 200, done.text
    result = done.json()
    assert sorted((item["chip"], item["version"]) for item in result["created"]) == [
        ("esp32", "station 0.7.0"), ("esp32s3", "station 0.7.0"),
    ]  # fmt: skip
    assert (
        result["created"][0]["notes"] == "From Forgejo package station-firmware 0.7.0"
    )
    listed = (await client.get(BASE + "/firmware/registry", headers=headers)).json()
    assert all(item["firmware_id"] for item in listed["releases"][0]["files"])

    again = (await client.post(BASE + "/firmware/registry/import", headers=headers,
                               json={"version": "0.7.0"})).json()  # fmt: skip
    assert again["created"] == [] and {item["reason"] for item in again["skipped"]} == {
        "already here"
    }
    missing = await client.post(BASE + "/firmware/registry/import", headers=headers,
                                json={"version": "1.0.0"})  # fmt: skip
    assert missing.status_code == 404


async def test_import_checks_the_registry_hash(
    client, superuser_token_headers, registry
):
    served, _seen = registry
    served["station-esp32.bin"] = image(chip_id=0x0000, version="station 0.7.1")
    result = (await client.post(BASE + "/firmware/registry/import",
                                headers=superuser_token_headers,
                                json={"version": "0.7.0"})).json()  # fmt: skip
    assert [item["chip"] for item in result["created"]] == ["esp32s3"]
    assert result["skipped"] == [{
        "name": "station-esp32.bin",
        "reason": "station-esp32.bin: the download does not match the registry's hash",
    }]  # fmt: skip


async def test_registry_needs_configuration_and_superuser(
    client, superuser_token_headers, normal_user_token_headers, monkeypatch
):
    monkeypatch.setattr(forgejo_settings(), "FORGEJO_URL", None)
    response = await client.get(BASE + "/firmware/registry",
                                headers=superuser_token_headers)  # fmt: skip
    assert response.status_code == 409
    denied = await client.get(BASE + "/firmware/registry",
                              headers=normal_user_token_headers)  # fmt: skip
    assert denied.status_code == 403

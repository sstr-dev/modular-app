import hashlib
import json
from datetime import timedelta

import httpx2
import pytest

from app.core.datetime import get_datetime_utc
from app.modules.devices import firmware, remote
from app.modules.devices.config import get_settings
from tests.modules.devices.test_api import BASE, device_auth, pair

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]
S3_INVENTORY = {
    "ip": "192.168.1.50",
    "api_port": 80,
    "chip": "ESP32-S3",
    "board": "ESP32S3_DEV",
    "actions": "nfc.read,ota",
}


@pytest.fixture(autouse=True)
def fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def image(
    chip_id: int = 0x0009,
    version: str | None = "station 0.6.0",
    board: str = "ESP32S3_DEV",
) -> bytes:
    """A minimal ESP app image: header, padding, optional version marker."""
    header = bytes([0xE9, 3, 2, 0x4F]) + bytes(8) + chip_id.to_bytes(2, "little")
    header += bytes(24 - len(header))
    marker = (
        f"STATION-FIRMWARE;version={version};board={board};".encode()
        if version
        else b""
    )
    return header + b"\x00" * 100 + marker + b"\xff" * 1000


async def upload(client, headers, content: bytes, **form: str):
    return await client.post(
        BASE + "/firmware",
        headers=headers,
        files={"file": ("firmware.bin", content, "application/octet-stream")},
        data=form,
    )


async def paired_station(client, headers, inventory=None) -> tuple[str, str, str]:
    device_id, token = await pair(client, headers)
    key = (
        await client.post(
            BASE + "/heartbeat",
            headers=device_auth(token),
            json={
                "firmware": "station 0.5.0",
                "has_command_key": False,
                "inventory": inventory or S3_INVENTORY,
            },
        )
    ).json()["command_key"]
    return device_id, token, key


def fake_station(key: str, received: list[dict], status: int = 202):
    def station(request: httpx2.Request) -> httpx2.Response:
        nonce = request.headers[remote.NONCE_HEADER]
        expected = remote.sign(
            bytes.fromhex(key),
            "POST",
            request.url.path,
            request.headers[remote.TIME_HEADER],
            nonce,
            body=request.content,
        )
        assert request.headers[remote.SIGNATURE_HEADER] == expected
        assert request.url.path == firmware.OTA_PATH
        received.append(json.loads(request.content))
        body = b'{"ok":true}' if status < 400 else b'{"error":"Update running"}'
        signature = remote.sign(bytes.fromhex(key), status, nonce, body=body)
        return httpx2.Response(
            status, content=body, headers={remote.SIGNATURE_HEADER: signature}
        )

    return httpx2.MockTransport(station)


def test_inspect_image_reads_chip_version_and_board(tmp_path):
    path = tmp_path / "firmware.bin"
    path.write_bytes(image())
    assert firmware.inspect_image(path) == {
        "chip": "esp32s3",
        "version": "station 0.6.0",
        "board": "ESP32S3_DEV",
    }
    path.write_bytes(image(chip_id=0, version=None))
    assert firmware.inspect_image(path) == {
        "chip": "esp32",
        "version": None,
        "board": None,
    }


@pytest.mark.parametrize(
    ("inventory", "chip"),
    [
        ({"chip": "ESP32-S3"}, "esp32s3"),
        ({"chip": "ESP32-D0WD-V3"}, "esp32"),
        ({"chip": "ESP32-C3"}, "esp32c3"),
        ({"chip_target": "esp32s2", "chip": "ESP32-S3"}, "esp32s2"),
        ({"chip": "RP2040"}, None),
        ({}, None),
    ],
)
def test_device_chip(inventory, chip):
    assert firmware.device_chip(inventory) == chip


async def test_upload_list_and_delete_firmware(
    client, superuser_token_headers, blob_storage
):
    content = image()
    response = await upload(client, superuser_token_headers, content, notes=" Fix ")
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["version"] == "station 0.6.0"
    assert item["chip"] == "esp32s3"
    assert item["board"] == "ESP32S3_DEV"
    assert item["size"] == len(content)
    assert item["sha256"] == hashlib.sha256(content).hexdigest()
    assert item["notes"] == "Fix"
    assert len(list(blob_storage.rglob(item["sha256"]))) == 1

    listing = await client.get(BASE + "/firmware", headers=superuser_token_headers)
    assert [entry["id"] for entry in listing.json()] == [item["id"]]

    response = await client.delete(
        f"{BASE}/firmware/{item['id']}", headers=superuser_token_headers
    )
    assert response.status_code == 204
    assert list(blob_storage.rglob(item["sha256"])) == []
    listing = await client.get(BASE + "/firmware", headers=superuser_token_headers)
    assert listing.json() == []


async def test_upload_rejects_other_files_and_needs_a_version(
    client, superuser_token_headers
):
    response = await upload(client, superuser_token_headers, b"not an image" * 10)
    assert response.status_code == 422
    assert "ESP32 app image" in response.json()["detail"]

    response = await client.post(
        BASE + "/firmware",
        headers=superuser_token_headers,
        files={"file": ("firmware.hex", image(), "application/octet-stream")},
    )
    assert response.status_code == 422

    unmarked = image(version=None)
    response = await upload(client, superuser_token_headers, unmarked)
    assert response.status_code == 422
    assert "enter the version" in response.json()["detail"]
    response = await upload(client, superuser_token_headers, unmarked, version="1.2")
    assert response.status_code == 201
    assert response.json()["version"] == "1.2"
    assert response.json()["board"] is None

    # A typed version must not contradict the marker.
    response = await upload(client, superuser_token_headers, image(), version="9")
    assert response.status_code == 422


async def test_firmware_needs_superuser(client, normal_user_token_headers):
    response = await client.get(BASE + "/firmware", headers=normal_user_token_headers)
    assert response.status_code == 403
    response = await upload(client, normal_user_token_headers, image())
    assert response.status_code == 403


async def test_update_flow(client, superuser_token_headers, monkeypatch):
    content = image()
    item = (await upload(client, superuser_token_headers, content)).json()
    device_id, token, key = await paired_station(client, superuser_token_headers)

    # No update pending: the device cannot fetch images.
    response = await client.get(
        f"{BASE}/firmware/{item['id']}/image", headers=device_auth(token)
    )
    assert response.status_code == 404

    received: list[dict] = []
    monkeypatch.setattr(remote, "transport", fake_station(key, received))
    response = await client.post(
        f"{BASE}/{device_id}/firmware-update",
        headers=superuser_token_headers,
        json={"firmware_id": item["id"]},
    )
    assert response.status_code == 202, response.text
    update = response.json()["update"]
    assert update["state"] == "sent"
    assert update["version"] == "station 0.6.0"
    assert response.json()["chip"] == "esp32s3"
    assert received == [
        {
            "path": f"/devices/firmware/{item['id']}/image",
            "size": len(content),
            "sha256": item["sha256"],
            "version": "station 0.6.0",
        }
    ]

    # The station downloads the image with its token; admins' tokens do not count.
    response = await client.get(
        f"{BASE}/firmware/{item['id']}/image", headers=superuser_token_headers
    )
    assert response.status_code == 401
    response = await client.get(
        f"/api/v1{received[0]['path']}", headers=device_auth(token)
    )
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-length"] == str(len(content))

    # Heartbeats with the old version keep it pending, the new one finishes it.
    await client.post(
        BASE + "/heartbeat",
        headers=device_auth(token),
        json={"firmware": "station 0.5.0"},
    )
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["update"]["state"] == "sent"
    await client.post(
        BASE + "/heartbeat",
        headers=device_auth(token),
        json={"firmware": "station 0.6.0"},
    )
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["update"]["state"] == "done"
    assert device["update"]["finished_at"] is not None
    assert device["firmware"] == "station 0.6.0"
    assert "update_error" not in device["status"]

    # Done: the image is no longer served to the device.
    response = await client.get(
        f"/api/v1{received[0]['path']}", headers=device_auth(token)
    )
    assert response.status_code == 404

    log = await client.get(
        "/api/v1/logs/", headers=superuser_token_headers, params={"limit": 10}
    )
    assert "device.firmware.update" in log.text


async def test_update_reported_failure(client, superuser_token_headers, monkeypatch):
    item = (await upload(client, superuser_token_headers, image())).json()
    device_id, token, key = await paired_station(client, superuser_token_headers)
    monkeypatch.setattr(remote, "transport", fake_station(key, []))
    await client.post(
        f"{BASE}/{device_id}/firmware-update",
        headers=superuser_token_headers,
        json={"firmware_id": item["id"]},
    )
    await client.post(
        BASE + "/heartbeat",
        headers=device_auth(token),
        json={"firmware": "station 0.5.0", "update_error": "SHA-256 mismatch"},
    )
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["update"]["state"] == "failed"
    assert device["update"]["error"] == "SHA-256 mismatch"


async def test_update_rejected_by_the_station_is_not_recorded(
    client, superuser_token_headers, monkeypatch
):
    item = (await upload(client, superuser_token_headers, image())).json()
    device_id, token, key = await paired_station(client, superuser_token_headers)
    monkeypatch.setattr(remote, "transport", fake_station(key, [], status=409))
    response = await client.post(
        f"{BASE}/{device_id}/firmware-update",
        headers=superuser_token_headers,
        json={"firmware_id": item["id"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Update running"
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["update"] is None
    response = await client.get(
        f"{BASE}/firmware/{item['id']}/image", headers=device_auth(token)
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("content", "inventory", "detail"),
    [
        (image(chip_id=0), S3_INVENTORY, "for esp32, the device has esp32s3"),
        (image(board="OTHER"), S3_INVENTORY, "for board OTHER"),
        (
            image(),
            {"ip": "192.168.1.50", "api_port": 80, "actions": "ota"},
            "did not report its chip",
        ),
        (image(), {**S3_INVENTORY, "actions": "nfc.read"}, "flash a current version"),
    ],
)
async def test_update_checks_compatibility(
    client, superuser_token_headers, monkeypatch, content, inventory, detail
):
    item = (await upload(client, superuser_token_headers, content)).json()
    device_id, _token, key = await paired_station(
        client, superuser_token_headers, inventory
    )
    received: list[dict] = []
    monkeypatch.setattr(remote, "transport", fake_station(key, received))
    response = await client.post(
        f"{BASE}/{device_id}/firmware-update",
        headers=superuser_token_headers,
        json={"firmware_id": item["id"]},
    )
    assert response.status_code == 409
    assert detail in response.json()["detail"]
    assert received == []


def test_update_status_times_out():
    requested = get_datetime_utc() - timedelta(minutes=11)
    raw = {
        "firmware_id": None,
        "version": "station 0.6.0",
        "state": "sent",
        "requested_at": requested.isoformat(),
    }
    status = firmware.update_status(raw)
    assert status is not None and status.state == "failed"
    assert "in time" in (status.error or "")
    raw["requested_at"] = get_datetime_utc().isoformat()
    status = firmware.update_status(raw)
    assert status is not None and status.state == "sent"
    assert firmware.update_status({}) is None


async def test_upload_rejects_repeats_and_reused_versions(
    client, superuser_token_headers
):
    assert (await upload(client, superuser_token_headers, image())).status_code == 201
    response = await upload(client, superuser_token_headers, image())
    assert response.status_code == 409
    assert "already uploaded as station 0.6.0" in response.json()["detail"]

    rebuilt = image() + b"\x01"
    response = await upload(client, superuser_token_headers, rebuilt)
    assert response.status_code == 409
    assert "raise the firmware version" in response.json()["detail"]

    # Same version for another chip or board is a different image.
    other_chip = await upload(client, superuser_token_headers, image(chip_id=0))
    assert other_chip.status_code == 201
    other_board = await upload(client, superuser_token_headers, image(board="B2"))
    assert other_board.status_code == 201


async def test_update_to_the_running_version_is_rejected(
    client, superuser_token_headers, monkeypatch
):
    item = (
        await upload(client, superuser_token_headers, image(version="station 0.5.0"))
    ).json()
    device_id, _token, key = await paired_station(client, superuser_token_headers)
    received: list[dict] = []
    monkeypatch.setattr(remote, "transport", fake_station(key, received))
    response = await client.post(
        f"{BASE}/{device_id}/firmware-update",
        headers=superuser_token_headers,
        json={"firmware_id": item["id"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "The device already runs station 0.5.0"
    assert received == []

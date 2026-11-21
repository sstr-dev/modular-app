import hashlib
import json
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.core.datetime import get_datetime_utc
from app.modules.devices import service as devices_service
from app.modules.devices.config import get_settings
from app.modules.devices.models import DevicePairing

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]
BASE = "/api/v1/devices"
PIN = "4711"


@pytest.fixture(autouse=True)
def fresh_settings():
    """Settings are cached; tests that change env variables must not leak them."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def device_auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Device {token}"}


async def start(client) -> dict:
    response = await client.post(BASE + "/pairing", json={"firmware": "station 0.1"})
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    return response.json()


async def poll(client, pairing: dict):
    return await client.post(
        f"{BASE}/pairing/{pairing['pairing_id']}/poll",
        json={"secret": pairing["secret"]},
    )


async def pair(client, headers, name: str = "Station 1") -> tuple[str, str]:
    pairing = await start(client)
    response = await client.post(
        BASE + "/pairing/claim",
        headers=headers,
        json={"code": pairing["code"], "name": name, "pin": PIN},
    )
    assert response.status_code == 201
    device_id = response.json()["id"]
    response = await poll(client, pairing)
    assert response.status_code == 200
    return device_id, response.json()["token"]


async def test_pairing_flow_and_heartbeat(client, superuser_token_headers):
    pairing = await start(client)
    assert len(pairing["code"]) == 6 and pairing["code"].isdigit()
    assert pairing["poll_seconds"] == get_settings().DEVICE_PAIRING_POLL_SECONDS

    response = await poll(client, pairing)
    assert response.json() == {
        "status": "pending",
        "device_id": None,
        "token": None,
        "pin": None,
    }

    response = await client.post(
        BASE + "/pairing/claim",
        headers=superuser_token_headers,
        json={"code": pairing["code"], "name": "  Workshop scale ", "pin": PIN},
    )
    assert response.status_code == 201
    device = response.json()
    assert device["name"] == "Workshop scale"
    assert device["firmware"] == "station 0.1"
    assert device["online"] is False
    assert device["has_token"] is False

    response = await poll(client, pairing)
    body = response.json()
    assert body["status"] == "approved" and body["device_id"] == device["id"]
    token = body["token"]
    assert token.startswith("dev.")
    # Only the PIN's PBKDF2 hash goes to the device.
    pin = body["pin"]
    assert PIN not in str(body)
    assert pin["iterations"] == devices_service.PIN_ITERATIONS
    expected = hashlib.pbkdf2_hmac(
        "sha256", PIN.encode(), bytes.fromhex(pin["salt"]), pin["iterations"]
    )
    assert pin["hash"] == expected.hex()

    response = await client.post(
        BASE + "/heartbeat",
        headers=device_auth(token),
        json={"firmware": "station 0.2", "rssi": -50, "uptime_s": 12},
    )
    assert response.status_code == 200
    beat = response.json()
    assert beat["name"] == "Workshop scale"
    assert beat["token"] is None
    assert beat["heartbeat_seconds"] == get_settings().DEVICE_HEARTBEAT_SECONDS

    response = await client.get(BASE + "/", headers=superuser_token_headers)
    [listed] = response.json()
    assert listed["online"] is True
    assert listed["has_token"] is True
    assert listed["firmware"] == "station 0.2"
    assert listed["status"] == {"rssi": -50, "uptime_s": 12}
    assert listed["last_ip"]
    assert "token_hash" not in listed and "next_token_hash" not in listed


async def test_claim_errors_and_permissions(
    client, superuser_token_headers, normal_user_token_headers
):
    pairing = await start(client)
    claim = {"code": pairing["code"], "name": "Station", "pin": PIN}
    response = await client.post(
        BASE + "/pairing/claim", headers=normal_user_token_headers, json=claim
    )
    assert response.status_code == 403
    response = await client.post(BASE + "/pairing/claim", json=claim)
    assert response.status_code == 401

    other = "000000" if pairing["code"] != "000000" else "000001"
    response = await client.post(
        BASE + "/pairing/claim",
        headers=superuser_token_headers,
        json={"code": other, "name": "Station", "pin": PIN},
    )
    assert response.status_code == 404

    response = await client.post(
        BASE + "/pairing/claim", headers=superuser_token_headers, json=claim
    )
    assert response.status_code == 201
    # A code pairs one device only.
    response = await client.post(
        BASE + "/pairing/claim", headers=superuser_token_headers, json=claim
    )
    assert response.status_code == 404

    for bad in (
        {"code": "12345", "name": "x", "pin": PIN},
        {"code": "123456", "name": "  ", "pin": PIN},
        {"code": "123456", "name": "x", "pin": "123"},
        {"code": "123456", "name": "x", "pin": "12ab"},
        {"code": "123456", "name": "x"},
    ):
        response = await client.post(
            BASE + "/pairing/claim", headers=superuser_token_headers, json=bad
        )
        assert response.status_code == 422
    response = await client.get(BASE + "/", headers=normal_user_token_headers)
    assert response.status_code == 403


async def test_poll_requires_secret_and_open_pairing(client, db):
    pairing = await start(client)
    response = await client.post(
        f"{BASE}/pairing/{pairing['pairing_id']}/poll",
        json={"secret": "x" * 32},
    )
    assert response.status_code == 404

    await db.exec(
        update(DevicePairing).values(
            expires_at=get_datetime_utc() - timedelta(seconds=1)
        )
    )
    await db.commit()
    response = await poll(client, pairing)
    assert response.status_code == 404


async def test_repeated_poll_replaces_token(client, superuser_token_headers):
    pairing = await start(client)
    await client.post(
        BASE + "/pairing/claim",
        headers=superuser_token_headers,
        json={"code": pairing["code"], "name": "Station", "pin": PIN},
    )
    first = (await poll(client, pairing)).json()["token"]
    second = (await poll(client, pairing)).json()["token"]
    assert first != second
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(first), json={}
    )
    assert response.status_code == 401
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(second), json={}
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    "authorization",
    [None, "Bearer abc", "Device ", "Device nonsense", "Device dev.zz.secret"],
)
async def test_heartbeat_rejects_missing_or_bad_token(client, authorization):
    headers = {"Authorization": authorization} if authorization else {}
    response = await client.post(BASE + "/heartbeat", headers=headers, json={})
    assert response.status_code == 401


async def test_wrong_secret_and_disabled_device(client, superuser_token_headers):
    device_id, token = await pair(client, superuser_token_headers)
    prefix, hex_id, _secret = token.split(".")
    response = await client.post(
        BASE + "/heartbeat",
        headers=device_auth(f"{prefix}.{hex_id}.wrong-secret"),
        json={},
    )
    assert response.status_code == 401

    response = await client.patch(
        f"{BASE}/{device_id}", headers=superuser_token_headers, json={"enabled": False}
    )
    assert response.json()["enabled"] is False
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(token), json={}
    )
    assert response.status_code == 403

    await client.patch(
        f"{BASE}/{device_id}", headers=superuser_token_headers, json={"enabled": True}
    )
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(token), json={}
    )
    assert response.status_code == 200


async def test_token_rotation_keeps_old_token_until_new_is_used(
    client, superuser_token_headers
):
    device_id, old = await pair(client, superuser_token_headers)
    response = await client.post(
        f"{BASE}/{device_id}/rotate-token", headers=superuser_token_headers
    )
    assert response.status_code == 200
    assert response.json()["rotation_requested_at"] is not None

    beat = await client.post(BASE + "/heartbeat", headers=device_auth(old), json={})
    lost = beat.json()["token"]
    assert lost and lost != old
    # The response got lost: the old token still works and a new one is issued.
    beat = await client.post(BASE + "/heartbeat", headers=device_auth(old), json={})
    new = beat.json()["token"]
    assert new and new not in (old, lost)
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(lost), json={}
    )
    assert response.status_code == 401

    beat = await client.post(BASE + "/heartbeat", headers=device_auth(new), json={})
    assert beat.status_code == 200 and beat.json()["token"] is None
    response = await client.post(BASE + "/heartbeat", headers=device_auth(old), json={})
    assert response.status_code == 401
    response = await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    assert response.json()["rotation_requested_at"] is None


async def test_rotation_needs_token_and_delete_revokes(client, superuser_token_headers):
    pairing = await start(client)
    response = await client.post(
        BASE + "/pairing/claim",
        headers=superuser_token_headers,
        json={"code": pairing["code"], "name": "Station", "pin": PIN},
    )
    unpaired = response.json()["id"]
    response = await client.post(
        f"{BASE}/{unpaired}/rotate-token", headers=superuser_token_headers
    )
    assert response.status_code == 409

    device_id, token = await pair(client, superuser_token_headers, "Second")
    response = await client.delete(
        f"{BASE}/{device_id}", headers=superuser_token_headers
    )
    assert response.status_code == 204
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(token), json={}
    )
    assert response.status_code == 401
    response = await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    assert response.status_code == 404


async def test_pending_pairings_are_capped(client, monkeypatch):
    monkeypatch.setenv("DEVICE_MAX_PENDING_PAIRINGS", "2")
    get_settings.cache_clear()
    await start(client)
    await start(client)
    response = await client.post(BASE + "/pairing", json={})
    assert response.status_code == 429


async def test_heartbeat_stores_inventory_and_status(client, superuser_token_headers):
    device_id, token = await pair(client, superuser_token_headers)
    inventory = {
        "chip": "ESP32-S3",
        "chip_revision": 2,
        "flash_bytes": 16777216,
        "psram": True,
        "nfc_reader": "PN532 v1.6",
        "display": None,
        "future_key": "new firmware may add keys",
    }
    response = await client.post(
        BASE + "/heartbeat",
        headers=device_auth(token),
        json={"rssi": -40, "free_heap": 200000, "inventory": inventory},
    )
    assert response.status_code == 200
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["inventory"] == inventory
    assert device["inventory_at"] is not None
    assert device["status"] == {"rssi": -40, "free_heap": 200000}

    # Heartbeats without inventory keep the stored one.
    await client.post(BASE + "/heartbeat", headers=device_auth(token), json={})
    device = (
        await client.get(f"{BASE}/{device_id}", headers=superuser_token_headers)
    ).json()
    assert device["inventory"] == inventory


@pytest.mark.parametrize(
    "inventory",
    [
        {f"k{i}": i for i in range(41)},
        {"": "empty key"},
        {"k" * 41: 1},
        {"text": "x" * 129},
        {"nested": {"a": 1}},
    ],
)
async def test_heartbeat_rejects_oversized_inventory(
    client, superuser_token_headers, inventory
):
    _device_id, token = await pair(client, superuser_token_headers)
    response = await client.post(
        BASE + "/heartbeat", headers=device_auth(token), json={"inventory": inventory}
    )
    assert response.status_code == 422


async def test_heartbeat_hands_out_command_key(client, superuser_token_headers, db):
    from app.core.encryption import decrypt_db_secret
    from app.modules.devices.models import Device

    device_id, token = await pair(client, superuser_token_headers)

    async def beat(body: dict) -> dict:
        response = await client.post(
            BASE + "/heartbeat", headers=device_auth(token), json=body
        )
        assert response.status_code == 200
        return response.json()

    async def stored() -> str | None:
        device = await db.get(Device, uuid.UUID(device_id), populate_existing=True)
        return device.command_key

    # Firmware without a local API: no key.
    first = await beat({})
    assert first["command_key"] is None and await stored() is None
    assert abs(first["server_epoch"] - time.time()) < 5
    # The server has none yet: a key even if the device thinks it has one.
    key = (await beat({"has_command_key": True}))["command_key"]
    assert len(key) == 64 and int(key, 16) >= 0
    encrypted = await stored()
    assert encrypted != key and decrypt_db_secret(encrypted) == key
    # Both have it: nothing new.
    assert (await beat({"has_command_key": True}))["command_key"] is None
    # The device lost it: a new one replaces the old.
    renewed = (await beat({"has_command_key": False}))["command_key"]
    assert renewed != key and decrypt_db_secret(await stored()) == renewed


async def test_set_pin_on_the_device(client, superuser_token_headers, monkeypatch):
    import httpx2

    from app.modules.devices import remote

    device_id, token = await pair(client, superuser_token_headers)
    key = (
        await client.post(
            BASE + "/heartbeat",
            headers=device_auth(token),
            json={
                "has_command_key": False,
                "inventory": {"ip": "192.168.1.50", "api_port": 80},
            },
        )
    ).json()["command_key"]
    received: list[dict] = []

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
        assert request.url.path == "/api/v1/pin"
        received.append(json.loads(request.content))
        body = b'{"ok":true}'
        signature = remote.sign(bytes.fromhex(key), 200, nonce, body=body)
        return httpx2.Response(
            200, content=body, headers={remote.SIGNATURE_HEADER: signature}
        )

    monkeypatch.setattr(remote, "transport", httpx2.MockTransport(station))
    response = await client.post(
        f"{BASE}/{device_id}/pin",
        headers=superuser_token_headers,
        json={"pin": "123456"},
    )
    assert response.status_code == 200, response.text
    [sent] = received
    assert "123456" not in str(sent)
    assert (
        sent["hash"]
        == devices_service.pin_hash("123456", bytes.fromhex(sent["salt"]))["hash"]
    )

    bad = await client.post(
        f"{BASE}/{device_id}/pin", headers=superuser_token_headers, json={"pin": "12"}
    )
    assert bad.status_code == 422
    log = await client.get(
        "/api/v1/logs/", headers=superuser_token_headers, params={"limit": 5}
    )
    assert log.status_code == 200 and "device.pin" in log.text
    assert "123456" not in log.text

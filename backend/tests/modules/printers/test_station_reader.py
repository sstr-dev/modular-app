"""Spool stations as NFC readers: signed requests to the station's local API."""

import json
import time

import httpx2
import pytest

from app.modules.devices import remote
from tests.modules.devices.test_api import device_auth, pair

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]
UID = "04A1B2C3D4E5F6"
NTAG215_USER_BYTES = 496
STATION_IP = "192.168.1.50"
INVENTORY = {
    "nfc_reader": "PN532 v1.6",
    "actions": "nfc.read,nfc.write",
    "ip": STATION_IP,
    "api_port": 80,
}


def blank_ntag215() -> bytearray:
    """Pages 0-3 (UID, lock bytes, CC for 496 bytes), empty NDEF, zeros."""
    header = bytes(12) + bytes([0xE1, 0x10, NTAG215_USER_BYTES // 8, 0x00])
    return bytearray(header + bytes([0x03, 0x00, 0xFE]) + bytes(NTAG215_USER_BYTES - 3))


class FakeStation:
    """The station's local API like the firmware: NTAG215 on a PN532.

    Checks the request signature, time and nonce and signs its answers.
    """

    def __init__(self, key: str):
        self.key = bytes.fromhex(key)
        self.memory = blank_ntag215()
        self.actions: list[str] = []
        self.nonces: set[str] = set()
        self.calls = 0

    def answer(self, status: int, data: dict, nonce: str) -> httpx2.Response:
        body = json.dumps(data).encode()
        signature = remote.sign(self.key, status, nonce, body=body)
        return httpx2.Response(
            status, content=body, headers={remote.SIGNATURE_HEADER: signature}
        )

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        assert request.url.host == STATION_IP and request.url.port in (None, 80)
        stamp = request.headers[remote.TIME_HEADER]
        nonce = request.headers[remote.NONCE_HEADER]
        expected = remote.sign(
            self.key, "POST", request.url.path, stamp, nonce, body=request.content
        )
        if (
            request.headers[remote.SIGNATURE_HEADER] != expected
            or abs(int(stamp) - time.time()) > 30
            or nonce in self.nonces
        ):
            return self.answer(401, {"error": "Bad signature"}, nonce)
        self.nonces.add(nonce)
        action = request.url.path.rsplit("/", 1)[-1]
        self.actions.append(f"nfc.{action}")
        params = json.loads(request.content)
        if action == "read":
            return self.answer(
                200,
                {
                    "uid": UID,
                    "memory": self.memory.hex(),
                    "tag_type": "NTAG215",
                    "container": "type2",
                    "block_size": 4,
                    "reader": "PN532",
                },
                nonce,
            )
        assert params["expect_uid"] == UID and params["start_block"] == 4
        data = bytes.fromhex(params["data"])
        start = params["start_block"] * 4
        written = [
            params["start_block"] + index
            for index in range(len(data) // 4)
            if self.memory[start + index * 4 : start + index * 4 + 4]
            != data[index * 4 : index * 4 + 4]
        ]
        self.memory[start : start + len(data)] = data
        return self.answer(200, {"written_blocks": written}, nonce)


async def station(
    client, headers, monkeypatch, inventory=INVENTORY
) -> tuple[str, FakeStation]:
    """A paired station with its key, reachable through a fake transport."""
    device_id, token = await pair(client, headers, "Bench station")
    beat = await client.post(
        "/api/v1/devices/heartbeat",
        headers=device_auth(token),
        json={"inventory": inventory, "has_command_key": False},
    )
    fake = FakeStation(beat.json()["command_key"])
    monkeypatch.setattr(remote, "transport", httpx2.MockTransport(fake))
    return device_id, fake


async def test_station_is_listed_as_reader(
    client, superuser_token_headers, monkeypatch
):
    device_id, _fake = await station(client, superuser_token_headers, monkeypatch)
    readers = (
        await client.get("/api/v1/nfc/readers", headers=superuser_token_headers)
    ).json()
    [listed] = [item for item in readers if item["kind"] == "station"]
    assert listed["instance_id"] == device_id and listed["name"] == "Bench station"
    assert listed["agent_name"] == "Spool station" and listed["agent_id"] is None
    assert listed["online"] and listed["can_read"] and listed["can_write"]


@pytest.mark.parametrize(
    ("inventory", "problem"),
    [
        ({"nfc_reader": None, "actions": "nfc.read,nfc.write"}, "no working NFC"),
        ({"nfc_reader": "PN532 v1.6"}, "Update the station firmware"),
    ],
)
async def test_station_reader_problems(
    client, superuser_token_headers, monkeypatch, inventory, problem
):
    device_id, fake = await station(
        client, superuser_token_headers, monkeypatch, inventory
    )
    readers = (
        await client.get("/api/v1/nfc/readers", headers=superuser_token_headers)
    ).json()
    [listed] = [item for item in readers if item["kind"] == "station"]
    assert not listed["can_read"] and problem in listed["problem"]
    response = await client.post(
        f"/api/v1/nfc/{device_id}/read", headers=superuser_token_headers
    )
    assert response.status_code == 409 and problem in response.json()["detail"]
    assert fake.calls == 0


async def test_read_and_write_through_station(
    client, superuser_token_headers, settings, monkeypatch
):
    del settings  # local inventory: profiles can be created
    headers = superuser_token_headers
    device_id, fake = await station(client, headers, monkeypatch)

    read = await client.post(f"/api/v1/nfc/{device_id}/read", headers=headers)
    assert read.status_code == 200, read.text
    tag = read.json()
    assert tag["uid"] == UID and tag["tag_type"] == "NTAG215"
    assert tag["container"] == "type2" and tag["blank"]
    assert tag["capacity"] == NTAG215_USER_BYTES

    profile = (
        await client.post(
            "/api/v1/filament-profiles",
            headers=headers,
            json={"name": "PLA Red", "manufacturer": "Acme", "material": "PLA"},
        )
    ).json()
    written = await client.post(
        f"/api/v1/nfc/{device_id}/write",
        headers=headers,
        json={
            "profile_id": profile["id"],
            "tag_format": "openspool",
            "expect_uid": UID,
        },
    )
    assert written.status_code == 200, written.text
    assert fake.actions == ["nfc.read", "nfc.read", "nfc.write", "nfc.read"]
    result = written.json()
    assert result["reading"]["format"] == "openspool"
    assert result["reading"]["profile_id"] == profile["id"]
    assert result["written_blocks"]
    assert b'"brand":"Acme"' in bytes(fake.memory)


async def test_station_errors(client, superuser_token_headers, monkeypatch):
    headers = superuser_token_headers
    device_id, fake = await station(client, headers, monkeypatch)
    url = f"/api/v1/nfc/{device_id}/read"

    # The station reports why it could not read.
    monkeypatch.setattr(
        remote,
        "transport",
        httpx2.MockTransport(
            lambda request: fake.answer(
                409,
                {"error": "No tag on the reader"},
                request.headers[remote.NONCE_HEADER],
            )
        ),
    )
    response = await client.post(url, headers=headers)
    assert response.status_code == 409
    assert response.json()["detail"] == "No tag on the reader"

    # An answer with a wrong signature is not trusted.
    wrong = FakeStation("00" * 32)
    monkeypatch.setattr(
        remote,
        "transport",
        httpx2.MockTransport(
            lambda request: wrong.answer(
                200, {"uid": UID}, request.headers[remote.NONCE_HEADER]
            )
        ),
    )
    response = await client.post(url, headers=headers)
    assert response.status_code == 502
    assert "not signed correctly" in response.json()["detail"]

    # A request signed with an old key is rejected by the station.
    monkeypatch.setattr(remote, "transport", httpx2.MockTransport(wrong))
    wrong.answer = fake.answer  # the station signs with its own (new) key
    response = await client.post(url, headers=headers)
    assert response.status_code == 502
    assert "rejected the request" in response.json()["detail"]

    def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    monkeypatch.setattr(remote, "transport", httpx2.MockTransport(unreachable))
    response = await client.post(url, headers=headers)
    assert response.status_code == 502
    assert f"not reachable at {STATION_IP}:80" in response.json()["detail"]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"ip": None}, "LAN address"),
        ({"ip": "127.0.0.1"}, "LAN address"),
        ({"api_port": 0}, "LAN address"),
    ],
)
async def test_station_without_usable_address(
    client, superuser_token_headers, monkeypatch, change, problem
):
    device_id, fake = await station(
        client, superuser_token_headers, monkeypatch, INVENTORY | change
    )
    response = await client.post(
        f"/api/v1/nfc/{device_id}/read", headers=superuser_token_headers
    )
    assert response.status_code == 409 and problem in response.json()["detail"]
    assert fake.calls == 0

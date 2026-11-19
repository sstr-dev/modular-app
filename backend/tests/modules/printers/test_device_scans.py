"""Tag scans reported by paired devices (spool station)."""

import pytest

from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import scans as tag_scans
from tests.modules.devices.test_api import device_auth, pair

pytestmark = pytest.mark.anyio
URL = "/api/v1/nfc/device-scans"
UID = "04A1B2C3D4E5F6"


async def _clear_scans():
    from app.modules.agents.store import communication_store

    async with communication_store() as store:
        await store.redis.delete(tag_scans._key(store))


async def test_device_scan_of_unknown_and_profile_tag(
    client, superuser_token_headers, db, settings
):
    del settings  # local inventory
    _device_id, token = await pair(client, superuser_token_headers, "Bench station")

    response = await client.post(URL, headers=device_auth(token), json={"uid": UID})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "uid": UID,
        "kind": "unknown",
        "title": None,
        "vendor": None,
        "material": None,
        "color_hex": None,
        "remaining_g": None,
        "spool_id": None,
        "profile_id": None,
        "error": None,
    }

    profile = FilamentProfile(
        name="PLA Red", manufacturer="Acme", material="PLA", color_hex="ff0000"
    )
    db.add(profile)
    await db.commit()
    assigned = await client.put(
        f"/api/v1/nfc/tags/{UID}",
        headers=superuser_token_headers,
        json={"profile_id": str(profile.id)},
    )
    assert assigned.status_code == 200, assigned.text
    body = (
        await client.post(URL, headers=device_auth(token), json={"uid": UID.lower()})
    ).json()
    assert body["kind"] == "profile"
    assert body["title"] == "PLA Red" and body["vendor"] == "Acme"
    assert body["material"] == "PLA" and body["color_hex"] == "#FF0000"
    assert body["profile_id"] == str(profile.id)


@pytest.mark.usefixtures("redis_available")
async def test_device_scan_of_spool_shows_in_scan_list(
    client, superuser_token_headers, fake
):
    del fake  # Spoolman with spool 7
    await _clear_scans()
    device_id, token = await pair(client, superuser_token_headers, "Bench station")
    await client.put(
        f"/api/v1/nfc/tags/{UID}",
        headers=superuser_token_headers,
        json={"spool_id": 7},
    )
    body = (
        await client.post(URL, headers=device_auth(token), json={"uid": UID})
    ).json()
    assert body["kind"] == "spool" and body["spool_id"] == 7
    assert body["title"] and body["remaining_g"] is not None
    assert body["color_hex"] is None or (
        body["color_hex"].startswith("#") and len(body["color_hex"]) == 7
    )

    [scan] = (
        await client.get("/api/v1/nfc/scans", headers=superuser_token_headers)
    ).json()
    assert scan["instance_id"] == device_id
    assert scan["reader_name"] == "Bench station"
    assert scan["owner"]["spool"]["id"] == 7
    assert scan["action"] is None  # devices never assign spools on their own


@pytest.mark.parametrize("uid", ["", "04A1", "XYZ12345", "04:A1:B2:C3", "0" * 34])
async def test_device_scan_rejects_bad_uids(client, superuser_token_headers, uid):
    _device_id, token = await pair(client, superuser_token_headers)
    response = await client.post(URL, headers=device_auth(token), json={"uid": uid})
    assert response.status_code == 422


async def test_device_scan_needs_device_token(
    client, superuser_token_headers, normal_user_token_headers
):
    for headers in ({}, superuser_token_headers, normal_user_token_headers):
        response = await client.post(URL, headers=headers, json={"uid": UID})
        assert response.status_code == 401
    device_id, token = await pair(client, superuser_token_headers)
    await client.patch(
        f"/api/v1/devices/{device_id}",
        headers=superuser_token_headers,
        json={"enabled": False},
    )
    response = await client.post(URL, headers=device_auth(token), json={"uid": UID})
    assert response.status_code == 403


def test_device_colors_are_normalized():
    assert tag_scans._hex_color("#ff8800") == "#FF8800"
    assert tag_scans._hex_color("ff8800cc") == "#FF8800"
    assert tag_scans._hex_color("red") is None
    assert tag_scans._hex_color(None) is None


async def test_scan_stations_list(
    client, superuser_token_headers, normal_user_token_headers
):
    url = "/api/v1/nfc/stations"
    assert (await client.get(url, headers=superuser_token_headers)).json() == []
    device_id, token = await pair(client, superuser_token_headers, "Bench station")
    # Paired but no heartbeat yet: listed, offline.
    [station] = (await client.get(url, headers=superuser_token_headers)).json()
    assert station == {"device_id": device_id, "name": "Bench station", "online": False}
    await client.post("/api/v1/devices/heartbeat", headers=device_auth(token), json={})
    [station] = (await client.get(url, headers=superuser_token_headers)).json()
    assert station["online"] is True
    # Needs printers:read (the plain test user has no printer rights).
    assert (await client.get(url, headers=normal_user_token_headers)).status_code == 403

    await client.patch(
        f"/api/v1/devices/{device_id}",
        headers=superuser_token_headers,
        json={"enabled": False},
    )
    assert (await client.get(url, headers=superuser_token_headers)).json() == []
    assert (await client.get(url)).status_code == 401

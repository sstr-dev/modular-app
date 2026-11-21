"""FilaMan spool/location tags: reading, and writing them through a station."""

import json

import pytest
from pydantic import SecretStr

from app.modules.printers.inventory import filaman
from app.modules.printers.nfc import filaman_tag, ndef, openspool
from app.modules.printers.nfc.formats import FILAMAN, decode_memory
from tests.modules.printers.test_station_reader import (
    NTAG215_USER_BYTES,
    UID,
    blank_ntag215,
    station,
)
from tests.modules.printers.test_tag_bindings import StatefulFilaman

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]


def ntag_with(payload: dict) -> bytes:
    """An NTAG215 memory with one application/json record."""
    record = ndef.Record(
        ndef.TNF_MEDIA, openspool.MIME_TYPE.encode(), json.dumps(payload).encode()
    )
    data = ndef.encode_tlv(ndef.encode_record(record))
    memory = blank_ntag215()
    memory[16 : 16 + len(data)] = data
    return bytes(memory)


def test_codec_ids_and_encoding():
    assert filaman_tag.spool_id({"spool_id": "21"}) == 21
    assert filaman_tag.spool_id({"sm_id": "7"}) == 7  # older tags
    assert filaman_tag.spool_id({"spool_id": "0"}) is None
    assert filaman_tag.spool_id({"spool_id": True}) is None
    assert filaman_tag.location_id({"location_id": 3, "spool_id": "0"}) == 3
    assert filaman_tag.is_filaman(b'{"protocol":"filaman","type":"PLA"}')
    assert not filaman_tag.is_filaman(b'{"protocol":"openspool","type":"PLA"}')
    assert not filaman_tag.is_filaman(b"not json")

    assert filaman_tag.encode(21) == b'{"spool_id":"21"}'
    extended = json.loads(filaman_tag.encode(21, {"type": "PLA", "min_temp": 200}))
    assert list(extended)[0] == "spool_id"
    assert extended == {
        "spool_id": "21",
        "protocol": "openspool",
        "version": "1.0",
        "type": "PLA",
        "min_temp": "200",
    }


def test_reading_spool_location_and_plain_openspool():
    spool = decode_memory(
        ntag_with(
            {
                "spool_id": "21",
                "protocol": "openspool",
                "version": "1.0",
                "type": "PETG",
                "color_hex": "FF0000",
                "brand": "Acme",
                "extra": 1,
            }
        ),
        "type2",
    )
    assert spool.format == "filaman"
    assert spool.spool_id == 21 and spool.location_id is None
    assert spool.main["type"] == "PETG"
    assert spool.unknown == {"main": {"extra": 1}}
    assert spool.suggested_profile["material"] == "PETG"
    assert spool.suggested_profile["manufacturer"] == "Acme"

    location = decode_memory(ntag_with({"location_id": 4, "spool_id": "0"}), "type2")
    assert location.format == "filaman"
    assert location.location_id == 4 and location.spool_id is None
    assert location.suggested_profile == {}

    # Without a spool or location it stays OpenSpool.
    plain = decode_memory(
        ntag_with({"protocol": "openspool", "version": "1.0", "type": "PLA"}),
        "type2",
    )
    assert plain.format == "openspool"


def test_spool_image_drops_extended_data_when_it_does_not_fit():
    class Profile:
        material = "PLA"
        manufacturer = "Acme " * 20
        color_hex = "#112233"
        nozzle_temp_min = 200
        nozzle_temp_max = 220

    roomy = FILAMAN.image(21, Profile(), "type2", NTAG215_USER_BYTES)  # type: ignore[arg-type]
    assert b'"protocol":"openspool"' in roomy
    tight = FILAMAN.image(21, Profile(), "type2", 48)  # type: ignore[arg-type]
    assert b'"protocol"' not in tight and b'"spool_id":"21"' in tight
    with pytest.raises(ndef.TagError):
        FILAMAN.image(21, None, "type5", 312)


async def test_write_filaman_spool_tag_through_station(
    client, superuser_token_headers, monkeypatch, fake_filaman, settings
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    server = StatefulFilaman(fake_filaman)
    monkeypatch.setattr(filaman, "request", server)
    headers = superuser_token_headers
    device_id, fake = await station(client, headers, monkeypatch)

    written = await client.post(
        f"/api/v1/nfc/{device_id}/write",
        headers=headers,
        json={"spool_id": 21, "tag_format": "filaman", "expect_uid": UID},
    )
    assert written.status_code == 200, written.text
    result = written.json()
    assert result["reading"]["format"] == "filaman"
    assert result["reading"]["spool_id"] == 21
    assert result["reading"]["spool"]["id"] == 21
    assert result["written_blocks"]
    assert b'{"spool_id":"21"' in bytes(fake.memory)
    # The UID went to the spool's free RFID slot as well.
    patch = [call for call in server.calls if call[0] == "PATCH"][-1]
    assert patch[2]["json"] == {"rfid_uid_2": UID}
    assert result["owner"]["spool"]["id"] == 21

    # Reading it again finds the spool from the content and the UID.
    read = (await client.post(f"/api/v1/nfc/{device_id}/read", headers=headers)).json()
    assert read["reading"]["spool"]["id"] == 21
    assert read["owner"]["source"] == "inventory"


async def test_filaman_write_rules(
    client, superuser_token_headers, monkeypatch, settings
):
    del settings  # no FilaMan/Spoolman from the local .env: local inventory
    headers = superuser_token_headers
    device_id, _fake = await station(client, headers, monkeypatch)
    url = f"/api/v1/nfc/{device_id}/write"
    # Spool tags need a spool, profile formats a profile.
    missing = await client.post(url, headers=headers, json={"tag_format": "filaman"})
    assert missing.status_code == 422
    mixed = await client.post(
        url, headers=headers, json={"tag_format": "openspool", "spool_id": 21}
    )
    assert mixed.status_code == 422
    # Without FilaMan as inventory there are no FilaMan spool ids.
    local = await client.post(
        url, headers=headers, json={"tag_format": "filaman", "spool_id": 21}
    )
    assert local.status_code == 409
    assert "FilaMan as spool inventory" in local.json()["detail"]


async def test_filaman_is_no_profile_format(client, superuser_token_headers, settings):
    del settings
    headers = superuser_token_headers
    formats = (
        await client.get("/api/v1/filament-profiles/tag-formats", headers=headers)
    ).json()
    assert "filaman" not in [item["key"] for item in formats]
    profile = (
        await client.post(
            "/api/v1/filament-profiles",
            headers=headers,
            json={"name": "PLA", "material": "PLA"},
        )
    ).json()
    preview = await client.get(
        f"/api/v1/filament-profiles/{profile['id']}/tags/filaman", headers=headers
    )
    assert preview.status_code == 422
    assert "spool list" in preview.json()["detail"]

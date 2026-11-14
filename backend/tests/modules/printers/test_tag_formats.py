"""Tag formats (OpenSpool next to OpenPrintTag), NDEF containers and NTAG tags."""

import json

import pytest

from agent import pcsc
from agent.modules import nfc as nfc_module
from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import ndef, openspool
from app.modules.printers.nfc.formats import (
    FORMATS,
    TagFormatKey,
    decode_memory,
    openspool_to_profile,
    profile_openspool,
)
from app.modules.printers.nfc.readers import tag_type
from tests.modules.printers.test_nfc import INSTANCE, reader  # noqa: F401
from tests.modules.printers.test_nfc_agent import FakeTag

URL = "/api/v1/filament-profiles"
NTAG_UID = "04A1B2C3D4E5F6"
ATR_NTAG = "3B8F8001804F0CA0000003060300030000000068"
ATR_CLASSIC = "3B8F8001804F0CA000000306030001000000006A"
ATR_ICODE = "3B8F8001804F0CA0000003060B00140000000077"


def ntag215() -> bytearray:
    """Factory NTAG215: UID pages, CC E1 10 3E 00, empty NDEF TLV, config pages."""
    memory = bytearray(135 * 4)
    memory[0:9] = bytes.fromhex(NTAG_UID[:6] + "00" + NTAG_UID[6:])
    memory[12:16] = bytes.fromhex("E1103E00")
    memory[16:20] = bytes.fromhex("0300FE00")
    memory[130 * 4 : 135 * 4] = b"\xaa" * 20  # dynamic lock + configuration
    return memory


class FakeNtag(FakeTag):
    def __init__(self):
        super().__init__(blocks=135)
        self.memory = ntag215()

    def transmit(self, apdu: bytes) -> pcsc.Response:
        if apdu == nfc_module.GET_UID:
            return pcsc.Response(bytes.fromhex(NTAG_UID), 0x9000)
        return super().transmit(apdu)


def profile(**values) -> FilamentProfile:
    base = {
        "name": "PLA Basic",
        "manufacturer": "Elegoo",
        "material": "PLA+",
        "color_hex": "#ff8800",
        "nozzle_temp_min": 200,
        "nozzle_temp_max": 230.4,
    }
    return FilamentProfile(**{**base, **values})


def test_openspool_codec_and_mapping():
    fields = profile_openspool(profile())
    payload = openspool.encode(fields)
    assert json.loads(payload) == {
        "protocol": "openspool",
        "version": "1.0",
        "type": "PLA",
        "color_hex": "FF8800",
        "brand": "Elegoo",
        "min_temp": "200",
        "max_temp": "230",
    }
    known, unknown = openspool.decode(b'{"protocol":"openspool","type":"PETG","x":1}')
    assert known == {"protocol": "openspool", "type": "PETG"} and unknown == {"x": 1}
    suggested = openspool_to_profile(
        {"type": "PETG", "subtype": "Matte", "brand": "Generic", "color_hex": "0a0b0c"}
    )
    assert suggested == {
        "name": "PETG Matte",
        "material": "PETG",
        "color_hex": "#0A0B0C",
        "diameter_mm": 1.75,
    }
    assert profile_openspool(profile(manufacturer=None))["brand"] == "Generic"
    with pytest.raises(ndef.TagError):
        openspool.decode(b"[1]")


def test_containers_and_decoding():
    item = FORMATS[TagFormatKey.OPENSPOOL]
    memory = ntag215()
    area = ndef.container(memory)
    assert area == ndef.Container("type2", 16, 496)
    assert ndef.message(memory, area) == []
    with pytest.raises(ndef.TagError, match="no NDEF message"):
        decode_memory(bytes(memory))
    data = item.image(profile(), "type2", area.data_size)
    memory[16 : 16 + len(data)] = data
    reading = decode_memory(bytes(memory), "type2")
    assert (reading.format, reading.container, reading.capacity) == (
        "openspool",
        "type2",
        496,
    )
    assert reading.main["type"] == "PLA" and reading.regions == {}
    # Type 5 layout (e.g. SLIX2) with its own CC.
    image = item.image(profile(), "type5", 312)
    assert image[:4] == bytes.fromhex("E1402700") and len(image) % 4 == 0
    assert decode_memory(image + bytes(312 - len(image))).format == "openspool"
    with pytest.raises(ndef.TagError, match="does not fit"):
        item.image(profile(name="x" * 100), "type2", 16)
    # OpenPrintTag is NFC-V only.
    with pytest.raises(ndef.TagError, match="NFC-V"):
        FORMATS[TagFormatKey.OPENPRINTTAG].image(profile(), "type2", 496)
    # A URI-only tag is no filament format.
    uri = ndef.encode_tlv(
        ndef.encode_record(ndef.Record(ndef.TNF_WELL_KNOWN, b"U", b"\x04example.org"))
    )
    memory = ntag215()
    memory[16 : 16 + len(uri)] = uri
    with pytest.raises(ndef.TagError, match=r"records: U"):
        decode_memory(bytes(memory))


def test_ntag_dumps():
    memory = ntag215()
    assert ndef.parse_dump(bytes(memory)) == bytes(memory)
    flipper = "Filetype: Flipper NFC device\nDevice type: NTAG215\n" + "".join(
        f"Page {page}: {memory[page * 4 : page * 4 + 4].hex(' ').upper()}\n"
        for page in range(135)
    )
    assert ndef.parse_dump(flipper.encode()) == bytes(memory)


def test_tag_type_from_atr():
    assert tag_type(ATR_NTAG) == ("NTAG / Ultralight", "type2")
    assert tag_type(ATR_CLASSIC) == ("MIFARE Classic 1K", None)
    assert tag_type(ATR_ICODE) == ("ISO 15693", "type5")
    assert tag_type(None) == (None, None) and tag_type("zz") == (None, None)


@pytest.mark.anyio
@pytest.mark.usefixtures("settings")
async def test_api_formats_preview_download_and_read(client, superuser_token_headers):
    headers = superuser_token_headers
    formats = (await client.get(f"{URL}/tag-formats", headers=headers)).json()
    assert [item["key"] for item in formats] == ["openprinttag", "openspool"]
    assert formats[1]["containers"] == ["type2", "type5"]
    created = (
        await client.post(
            URL,
            headers=headers,
            json={
                "name": "PLA Basic",
                "manufacturer": "Elegoo",
                "material": "PLA",
                "color_hex": "#FF8800",
                "nozzle_temp_min": 200,
            },
        )
    ).json()
    shown = (
        await client.get(f"{URL}/{created['id']}/tags/openspool", headers=headers)
    ).json()
    assert shown["capacity"] == 496 and shown["fields"]["color_hex"] == "FF8800"
    assert shown["missing"] == ["nozzle_temp_max"]
    download = await client.get(
        f"{URL}/{created['id']}/tags/openspool/download", headers=headers
    )
    assert download.headers["content-type"] == "application/json"
    assert "PLA-Basic.json" in download.headers["content-disposition"]
    assert json.loads(download.content)["brand"] == "Elegoo"
    unknown = await client.get(f"{URL}/{created['id']}/tags/tigertag", headers=headers)
    assert unknown.status_code == 422

    # An NTAG dump matches by brand, material and color.
    memory = ntag215()
    data = FORMATS[TagFormatKey.OPENSPOOL].image(profile(), "type2", 496)
    memory[16 : 16 + len(data)] = data
    read = (
        await client.post(
            f"{URL}/tags/read",
            headers=headers,
            files={"file": ("tag.bin", bytes(memory))},
        )
    ).json()
    assert read["format"] == "openspool" and read["profile_id"] == created["id"]
    assert read["suggested_profile"]["nozzle_temp_max"] == 230


@pytest.mark.anyio
async def test_write_openspool_to_ntag(
    client,
    superuser_token_headers,
    reader,  # noqa: F811
):
    headers = superuser_token_headers
    reader.tag = FakeNtag()
    reader.atr = ATR_NTAG
    blank = (await client.post(f"/api/v1/nfc/{INSTANCE}/read", headers=headers)).json()
    assert blank["blank"] and blank["uid"] == NTAG_UID
    assert (blank["tag_type"], blank["container"], blank["capacity"]) == (
        "NTAG / Ultralight",
        "type2",
        496,
    )
    created = (
        await client.post(
            URL,
            headers=headers,
            json={"name": "PETG", "manufacturer": "Elegoo", "material": "PETG"},
        )
    ).json()
    refused = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=headers,
        json={"profile_id": created["id"]},  # default: OpenPrintTag
    )
    assert refused.status_code == 422 and "NFC-V" in refused.json()["detail"]
    written = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=headers,
        json={"profile_id": created["id"], "tag_format": "openspool"},
    )
    assert written.status_code == 200, written.text
    result = written.json()
    assert result["reading"]["format"] == "openspool"
    assert result["reading"]["profile_id"] == created["id"]
    # Only data pages changed: never UID/CC (0-3) or lock/config pages.
    assert min(reader.tag.writes) >= 4 and max(reader.tag.writes) < 130
    assert reader.tag.memory[:16] == ntag215()[:16]

    reader.tag = FakeTag(blocks=0)  # MIFARE Classic: nothing readable
    reader.atr = ATR_CLASSIC
    classic = await client.post(f"/api/v1/nfc/{INSTANCE}/read", headers=headers)
    assert classic.status_code == 200, classic.text
    body = classic.json()
    assert body["tag_type"] == "MIFARE Classic 1K" and body["memory_bytes"] == 0
    assert "ID tag" in body["format_error"] and body["owner"]["source"] is None
    no_data = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=headers,
        json={"profile_id": created["id"], "tag_format": "openspool"},
    )
    assert no_data.status_code == 422 and "authentication" in no_data.json()["detail"]

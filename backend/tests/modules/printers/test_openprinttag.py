import json
import math
from pathlib import Path

import pytest

from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import ndef
from app.modules.printers.nfc import openprinttag as opt
from app.modules.printers.nfc.formats import (
    main_to_profile,
    material_type,
    profile_main,
)

VECTORS = Path(__file__).parent / "openprinttag_vectors"
EXPECTED = json.loads((VECTORS / "expected.json").read_text())


def same(actual, expected) -> bool:
    if isinstance(expected, float) or isinstance(actual, float):
        return math.isclose(actual, expected, rel_tol=1e-3)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same(a, b) for a, b in zip(actual, expected, strict=True)
        )
    return actual == expected


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_official_vectors_decode(name):
    tag = opt.decode((VECTORS / f"{name}_data.bin").read_bytes())
    expected = EXPECTED[name]
    for section in ("meta", "main", "aux"):
        values = getattr(tag, section).values if getattr(tag, section) else {}
        wanted = expected["data"].get(section) or {}
        assert set(values) == set(wanted), section
        for key, value in wanted.items():
            assert same(values[key], value), (section, key)
    assert tag.uris == ([expected["uri"]] if expected["uri"] else [])
    uid = bytes.fromhex(expected["tag_uid"]) if expected["tag_uid"] else None
    assert opt.uuids(tag.main.values, uid) == expected["uuids"]


def test_unknown_keys_and_enum_items_are_kept():
    tag = opt.decode((VECTORS / "05_data.bin").read_bytes())
    assert tag.main.unknown == {65535: "test"}
    assert tag.main.values["tags"] == ["glitter", 9429]
    # Re-encoding keeps them.
    image = opt.encode(tag.main.values | {"material_name": "x"})
    assert opt.decode(image).main.values["tags"] == ["glitter", 9429]
    section = opt.encode_section("main", {"material_class": "FFF"}, tag.main.unknown)
    assert opt.decode_payload(b"\xa0" + section).main.unknown == {65535: "test"}


@pytest.mark.parametrize("name", ["01", "02", "04"])
def test_encode_round_trip(name):
    main = EXPECTED[name]["data"]["main"]
    image = opt.encode(main)
    assert len(image) == opt.DEFAULT_CAPACITY
    assert image[:4] == bytes([0xE1, 0x40, 312 // 8, 0x00]) and image[-1] == 0xFE
    tag = opt.decode(image)
    for key, value in main.items():
        assert same(tag.main.values[key], value), key
    assert tag.regions["aux"].size >= opt.MIN_AUX_SIZE
    assert tag.aux is not None and tag.aux.values == {}


def test_aux_offset_is_block_aligned():
    image = opt.encode({"material_class": "FFF", "material_name": "PLA"})
    record_start = image.index(opt.MIME_TYPE.encode()) + len(opt.MIME_TYPE)
    tag = opt.decode(image)
    assert (record_start + tag.regions["aux"].offset) % opt.BLOCK == 0


def test_capacity_limits_and_errors():
    big = {
        "material_class": "FFF",
        "material_name": "x" * 63,
        "brand_name": "y" * 31,
    }
    assert len(opt.encode(big, capacity=200)) == 200
    with pytest.raises(ndef.TagError, match="does not fit"):
        opt.encode(big, capacity=104)
    with pytest.raises(ndef.TagError, match="multiple of 8"):
        opt.encode(big, capacity=100)
    with pytest.raises(ndef.TagError, match="at most 31"):
        opt.encode({"brand_name": "z" * 32})
    with pytest.raises(ndef.TagError, match="unknown item"):
        opt.encode({"material_type": "Unobtainium"})
    with pytest.raises(ndef.TagError, match="capability container"):
        opt.decode(b"\x00" * 16)
    no_record = bytes([0xE1, 0x40, 0x02, 0x00, 0x03, 0x00, 0xFE]) + bytes(9)
    with pytest.raises(ndef.TagError, match="No OpenPrintTag record"):
        opt.decode(no_record)


def test_floats_are_compact():
    # Half floats (max. ~0.05 % error) in their range, else single precision.
    assert len(opt.encode_section("main", {"density": 1.24}, indefinite=False)) == 6
    assert opt._compact(220.0) == 220
    assert math.isclose(opt._compact(0.04), 0.04, rel_tol=1e-3)
    assert len(opt.encode_section("main", {"density": 70000.5}, indefinite=False)) == 8


def test_hex_and_flipper_dumps():
    image = (VECTORS / "01_data.bin").read_bytes()
    assert ndef.parse_dump(image) == image
    assert ndef.parse_dump(image.hex(" ").encode()) == image
    flipper = f"Filetype: Flipper NFC device\nData Content: {image.hex(' ').upper()}\n"
    assert ndef.parse_dump(flipper.encode()) == image
    with pytest.raises(ndef.TagError):
        ndef.parse_dump(b"\x89PNG not a dump")


def test_profile_mapping_round_trip():
    profile = FilamentProfile(
        name="Prusament PLA",
        manufacturer="Prusament",
        material="PLA+",
        color_name="Galaxy Black",
        color_hex="#3D3E3D",
        diameter_mm=1.75,
        density=1.24,
        nozzle_temp_min=205,
        nozzle_temp_max=225,
        bed_temp_min=40,
        bed_temp_max=60,
        drying_temp=50,
        drying_hours=6,
        filament_weight_g=1000,
        spool_weight_g=193,
        sku="PRM-PLA-GB",
        pressure_advance=0.04,
    )
    main = profile_main(profile)
    assert main["material_type"] == "PLA" and main["material_class"] == "FFF"
    assert main["material_name"] == "Prusament PLA Galaxy Black"
    assert main["drying_time"] == 360 and main["primary_color"] == "#3D3E3D"
    assert "pressure_advance" not in main  # not part of the specification
    tag = opt.decode(opt.encode(main))
    back = main_to_profile(tag.main.values)
    assert back["name"] == "Prusament PLA Galaxy Black"
    assert back["material"] == "PLA" and back["color_hex"] == "#3d3e3d"
    assert (back["nozzle_temp_min"], back["drying_hours"]) == (205, 6)
    assert back["spool_weight_g"] == 193 and back["sku"] == "PRM-PLA-GB"
    assert material_type("Hyper PETG") == "PETG" and material_type("Wood") is None


URL = "/api/v1/filament-profiles"


@pytest.mark.anyio
@pytest.mark.usefixtures("settings")
async def test_api_preview_download_and_read(
    client, superuser_token_headers, normal_user_token_headers
):
    headers = superuser_token_headers
    profile = (
        await client.post(
            URL,
            headers=headers,
            json={
                "name": "PLA Prusa",
                "color_name": "Galaxy Black",
                "manufacturer": "Prusament",
                "material": "PLA",
                "density": 1.24,
                "nozzle_temp_min": 205,
            },
        )
    ).json()
    shown = await client.get(
        f"{URL}/{profile['id']}/tags/openprinttag", headers=headers
    )
    assert shown.status_code == 200, shown.text
    body = shown.json()
    # Same material UUID as Prusa's own tag (01): brand + "PLA Prusa Galaxy Black".
    assert body["material_uuid"] == EXPECTED["01"]["uuids"]["material_uuid"]
    assert body["fields"]["min_print_temperature"] == 205
    assert body["used_bytes"] < body["room_bytes"] and "bed_temp_min" in body["missing"]
    too_small = await client.get(
        f"{URL}/{profile['id']}/tags/openprinttag",
        headers=headers,
        params={"capacity": 64},
    )
    assert too_small.status_code == 422

    image = await client.get(
        f"{URL}/{profile['id']}/tags/openprinttag/download", headers=headers
    )
    assert image.headers["content-type"] == "application/octet-stream"
    assert "PLA-Prusa-Galaxy-Black.bin" in image.headers["content-disposition"]
    assert len(image.content) == 312

    # Reading Prusa's tag finds the profile through the material UUID.
    read = await client.post(
        f"{URL}/tags/read",
        headers=normal_user_token_headers,
        files={"file": ("tag.bin", (VECTORS / "01_data.bin").read_bytes())},
    )
    assert read.status_code == 403  # needs printers:read
    read = await client.post(
        f"{URL}/tags/read",
        headers=headers,
        files={"file": ("tag.bin", (VECTORS / "01_data.bin").read_bytes())},
    )
    result = read.json()
    assert (result["format"], result["container"]) == ("openprinttag", "type5")
    assert result["profile_id"] == profile["id"]
    assert result["main"]["brand_name"] == "Prusament"
    assert result["uris"] == ["https://3dtag.org/s/334c54f088"]
    assert result["suggested_profile"]["nozzle_temp_max"] == 225
    assert result["regions"]["aux"] == {"offset": 210, "size": 35, "used": 1}
    unknown = await client.post(
        f"{URL}/tags/read",
        headers=headers,
        files={"file": ("tag.bin", (VECTORS / "05_data.bin").read_bytes())},
    )
    assert unknown.json()["unknown"] == {"main": {"65535": "test"}}
    assert unknown.json()["profile_id"] is None
    broken = await client.post(
        f"{URL}/tags/read", headers=headers, files={"file": ("x", b"nope")}
    )
    assert broken.status_code == 422


@pytest.mark.anyio
async def test_remaining_weight_from_aux(client, superuser_token_headers, settings):
    del settings
    image = opt.encode(
        {"material_class": "FFF", "actual_netto_full_weight": 1012},
        aux={"consumed_weight": 250.5},
    )
    read = await client.post(
        f"{URL}/tags/read",
        headers=superuser_token_headers,
        files={"file": ("tag.bin", image)},
    )
    assert read.json()["remaining_weight_g"] == 761.5

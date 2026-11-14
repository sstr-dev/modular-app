"""FilaMan custom fields filling profile fields (sync) and standard fields (action)."""

import copy

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.modules.printers.inventory import custom_fields, filaman
from app.modules.printers.models import FilamentProfile
from app.modules.printers.settings import DEFAULT_CUSTOM_FIELDS
from tests.modules.printers.inventory_data import FILAMAN_FILAMENT

MAPPING = custom_fields.parse(
    DEFAULT_CUSTOM_FIELDS + "; max_volumetric_speed=max_volumetric_peed"
)
CUSTOM = {
    "spoolman_extra": {
        "default_temp_c": "[255,275]",
        "default_bed_temp_c": "[80,100]",
    },
    "drying_temp": 70,
    "max_volumetric_peed": "12",
    "article_number": "115001A",
    "comment": "Bed: 80-100",
}


def test_parse_and_convert():
    assert ("nozzle_temp", "spoolman_extra.default_temp_c") in MAPPING
    with pytest.raises(ValueError, match="unknown profile field"):
        custom_fields.parse("hotend=x")
    with pytest.raises(ValueError, match="field=path"):
        custom_fields.parse("nozzle_temp")
    assert custom_fields.parse(" ;\n") == []
    found = custom_fields.values(CUSTOM, MAPPING)
    assert found == {
        "nozzle_temp_min": 255,
        "nozzle_temp_max": 275,
        "bed_temp_min": 80,
        "bed_temp_max": 100,
        "drying_temp": 70,
        "max_volumetric_speed": 12,
        "sku": "115001A",
        "notes": "Bed: 80-100",
    }
    # Other range spellings and single values (upper bound).
    ranges = custom_fields.parse("nozzle_temp=a; bed_temp=b")
    assert custom_fields.values({"a": "215-245", "b": 60}, ranges) == {
        "nozzle_temp_min": 215,
        "nozzle_temp_max": 245,
        "bed_temp_max": 60,
    }
    assert custom_fields.values({"a": "hot"}, ranges) == {}
    # Only empty fields are filled.
    assert (
        custom_fields.fill({"drying_temp": 65, "sku": ""}, CUSTOM, MAPPING)["sku"]
        == "115001A"
    )
    assert "drying_temp" not in custom_fields.fill({"drying_temp": 65}, CUSTOM, MAPPING)


def test_standard_values_win():
    raw = {
        **FILAMAN_FILAMENT,
        "extruder_temp_range_c": {"min": 240, "max": 260},
        "custom_fields": CUSTOM,
    }
    profile = filaman.to_profile(raw, MAPPING)
    assert (profile["nozzle_temp_min"], profile["nozzle_temp_max"]) == (240, 260)
    assert (profile["bed_temp_min"], profile["bed_temp_max"]) == (80, 100)
    assert profile["sku"] == "115001A" and profile["notes"] == "Bed: 80-100"
    assert filaman.to_profile(raw)["bed_temp_min"] is None  # without mapping


class Filaments:
    """FilaMan filaments endpoint with PATCH."""

    def __init__(self, base):
        self.base = base
        self.items = [
            {**copy.deepcopy(FILAMAN_FILAMENT), "custom_fields": CUSTOM},
            {
                **copy.deepcopy(FILAMAN_FILAMENT),
                "id": 4,
                "designation": "Done",
                "extruder_temp_range_c": {"min": 200, "max": 220},
                "bed_temp_range_c": {"min": 60, "max": 60},
                "drying_temp_c": 50,
                "max_volumetric_speed_mm3_s": 15,
                "manufacturer_sku": "X",
                "custom_fields": CUSTOM,
            },
        ]
        self.patches = []

    async def __call__(self, method, path, **kwargs):
        if method == "GET" and path == "/filaments":
            return {"page": 1, "page_size": 200, "total": 2, "items": self.items}
        if method == "PATCH" and path.startswith("/filaments/"):
            self.patches.append((path, kwargs["json"]))
            item = next(i for i in self.items if path.endswith(f"/{i['id']}"))
            item.update(kwargs["json"])
            return item
        return await self.base(method, path, **kwargs)


@pytest.mark.anyio
async def test_fill_action_and_sync(
    client,
    superuser_token_headers,
    normal_user_token_headers,
    db,
    fake_filaman,
    settings,
    monkeypatch,
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    monkeypatch.setattr(
        "app.modules.printers.inventory.filaman._mapping", _async(MAPPING)
    )
    server = Filaments(fake_filaman)
    monkeypatch.setattr(filaman, "request", server)
    url = "/api/v1/spool-inventory/custom-fields/fill"
    denied = await client.post(url, headers=normal_user_token_headers)
    assert denied.status_code == 403

    preview = (await client.post(url, headers=superuser_token_headers)).json()
    assert [item["filament_id"] for item in preview] == [3]  # #4 is complete
    assert preview[0]["values"]["nozzle_temp_min"] == 255
    assert "notes" not in preview[0]["values"]  # local only
    assert server.patches == []

    applied = await client.post(
        url, headers=superuser_token_headers, params={"apply": True}
    )
    assert applied.status_code == 200, applied.text
    [(path, body)] = server.patches
    assert path == "/filaments/3"
    assert body == {
        "extruder_temp_range_c": {"min": 255, "max": 275},
        "bed_temp_range_c": {"min": 80, "max": 100},
        "drying_temp_c": 70,
        "max_volumetric_speed_mm3_s": 12,
        "manufacturer_sku": "115001A",
    }
    # Synced afterwards: the profile has the values, notes from the comment.
    profile = (
        await db.exec(select(FilamentProfile).where(FilamentProfile.external_id == "3"))
    ).one()
    assert (profile.bed_temp_min, profile.sku) == (80, "115001A")
    assert profile.notes == "Bed: 80-100"
    again = (await client.post(url, headers=superuser_token_headers)).json()
    assert again == []


def _async(value):
    async def result():
        return value

    return result

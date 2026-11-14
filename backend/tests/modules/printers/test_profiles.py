import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.modules.printers.inventory import filaman, spoolman
from app.modules.printers.models import FilamentProfile
from tests.modules.printers.inventory_data import FILAMAN_FILAMENT

pytestmark = pytest.mark.anyio
URL = "/api/v1/filament-profiles"

RICH_FILAMENT = {
    **FILAMAN_FILAMENT,
    "manufacturer_sku": "PRM-PLA-GB",
    "price": 24.99,
    "default_spool_weight_g": 193,
    "extruder_temp_range_c": {"min": 205, "max": 225},
    "bed_temp_range_c": {"min": 55, "max": 65},
    "cooling_fan_range_percent": {"min": 50, "max": 100},
    "drying_temp_c": 50,
    "drying_time_hours": 6,
    "max_volumetric_speed_mm3_s": 15,
    "flow_ratio": 0.98,
    "pressure_advance_k": 0.04,
}


@pytest.mark.usefixtures("settings")
async def test_local_profiles_crud(client, superuser_token_headers):
    body = {
        "name": "  Galaxy Black ",
        "material": "PLA",
        "color_hex": "1a1a1a",
        "nozzle_temp_min": 205,
        "nozzle_temp_max": 225,
    }
    created = await client.post(URL, headers=superuser_token_headers, json=body)
    assert created.status_code == 201, created.text
    profile = created.json()
    assert (profile["name"], profile["color_hex"], profile["provider"]) == (
        "Galaxy Black",
        "#1A1A1A",
        None,
    )
    assert profile["synced_fields"] == [] and profile["diameter_mm"] == 1.75

    bad = await client.patch(
        f"{URL}/{profile['id']}",
        headers=superuser_token_headers,
        json={"nozzle_temp_min": 240},
    )
    assert bad.status_code == 422 and "nozzle_temp_min" in bad.json()["detail"]
    changed = await client.patch(
        f"{URL}/{profile['id']}",
        headers=superuser_token_headers,
        json={"pressure_advance": 0.04, "notes": None},
    )
    assert changed.json()["pressure_advance"] == 0.04
    assert changed.json()["nozzle_temp_min"] == 205  # untouched

    listed = (await client.get(URL, headers=superuser_token_headers)).json()
    assert listed["provider"] is None and len(listed["profiles"]) == 1
    deleted = await client.delete(
        f"{URL}/{profile['id']}", headers=superuser_token_headers
    )
    assert deleted.status_code == 204


async def test_filaman_sync_and_write_back(
    client, superuser_token_headers, db, fake_filaman, settings, monkeypatch
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    page = {"page": 1, "page_size": 200, "total": 1}
    fake_filaman.routes[("GET", "/filaments")] = {**page, "items": [RICH_FILAMENT]}
    fake_filaman.routes[("PATCH", "/filaments/3")] = RICH_FILAMENT

    # FilaMan leads: no local profiles.
    refused = await client.post(
        URL, headers=superuser_token_headers, json={"name": "x", "material": "PLA"}
    )
    assert refused.status_code == 409

    result = await client.post(f"{URL}/sync", headers=superuser_token_headers)
    assert result.json() == {"created": 1, "updated": 0, "removed": 0}
    [profile] = (await client.get(URL, headers=superuser_token_headers)).json()[
        "profiles"
    ]
    assert profile["provider"] == "filaman" and profile["external_id"] == "3"
    assert (profile["manufacturer"], profile["color_name"]) == ("Prusa", "Galaxy Black")
    assert (profile["nozzle_temp_min"], profile["nozzle_temp_max"]) == (205, 225)
    assert profile["price_per_kg"] == 24.99 and profile["pressure_advance"] == 0.04
    assert "color_hex" in profile["locked_fields"]

    # Locked relation fields are changed in FilaMan.
    locked = await client.patch(
        f"{URL}/{profile['id']}",
        headers=superuser_token_headers,
        json={"manufacturer": "Other"},
    )
    assert locked.status_code == 422
    changed = await client.patch(
        f"{URL}/{profile['id']}",
        headers=superuser_token_headers,
        json={"nozzle_temp_max": 230, "price_per_kg": 30, "notes": "local note"},
    )
    assert changed.status_code == 200, changed.text
    [patch] = [call for call in fake_filaman.calls if call[0] == "PATCH"]
    assert patch[2]["json"] == {
        "extruder_temp_range_c": {"min": 205, "max": 230},
        "price": 30.0,
    }

    # Sync keeps local-only fields and removes filaments deleted in FilaMan.
    again = await client.post(f"{URL}/sync", headers=superuser_token_headers)
    assert again.json()["updated"] == 1  # FilaMan still answers 225
    row = (await db.exec(select(FilamentProfile))).one()
    await db.refresh(row)
    assert row.notes == "local note" and row.nozzle_temp_max == 225
    fake_filaman.routes[("GET", "/filaments")] = {**page, "total": 0, "items": []}
    gone = await client.post(f"{URL}/sync", headers=superuser_token_headers)
    assert gone.json()["removed"] == 1
    refused = await client.delete(
        f"{URL}/{profile['id']}", headers=superuser_token_headers
    )
    assert refused.status_code == 404


async def test_spoolman_mapping_keeps_unsupported_fields_local(
    client, superuser_token_headers, fake
):
    fake.routes[("GET", "/filament")] = [
        {
            "id": 1,
            "name": "Galaxy Black",
            "material": "PLA",
            "color_hex": "1a1a1a",
            "vendor": {"name": "Prusament"},
            "weight": 1000,
            "price": 25,
            "settings_extruder_temp": 215,
        }
    ]
    fake.routes[("PATCH", "/filament/1")] = {}
    assert (await client.post(f"{URL}/sync", headers=superuser_token_headers)).json()[
        "created"
    ] == 1
    [profile] = (await client.get(URL, headers=superuser_token_headers)).json()[
        "profiles"
    ]
    assert profile["nozzle_temp_max"] == 215 and profile["nozzle_temp_min"] is None
    assert profile["price_per_kg"] == 25
    await client.patch(
        f"{URL}/{profile['id']}",
        headers=superuser_token_headers,
        json={"drying_temp": 50, "color_hex": "#00FF00", "nozzle_temp_max": 220.4},
    )
    [patch] = [call for call in fake.calls if call[0] == "PATCH"]
    assert patch[2]["json"] == {"color_hex": "00FF00", "settings_extruder_temp": 220}


def test_price_needs_weight():
    from app.core.exceptions import DomainError

    merged = {"price_per_kg": 20, "filament_weight_g": None}
    with pytest.raises(DomainError):
        filaman.profile_patch({"price_per_kg": 20}, merged)
    with pytest.raises(DomainError):
        spoolman.profile_patch({"price_per_kg": 20}, merged)


async def test_read_requires_permission(client, normal_user_token_headers):
    assert (await client.get(URL, headers=normal_user_token_headers)).status_code == 403


async def test_filaman_spool_links_tool_profile_and_prices_usage(
    client, superuser_token_headers, db, db_engine, fake_filaman, settings, monkeypatch
):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel.ext.asyncio.session import AsyncSession

    from app.modules.printers.inventory import usage
    from app.modules.printers.models import Printer, PrintJob
    from tests.modules.printers.inventory_data import FILAMAN_SPOOL
    from tests.modules.printers.test_inventory import job_for

    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    page = {"page": 1, "page_size": 200, "total": 1}
    fake_filaman.routes[("GET", "/filaments")] = {**page, "items": [RICH_FILAMENT]}
    headers = superuser_token_headers
    printer = Printer(name="MK4", provider="prusalink")
    legacy = Printer(name="Legacy", provider="prusalink")
    db.add_all([printer, legacy])
    await db.commit()
    # Assigned before profiles existed: linked when the print is recorded.
    await client.put(
        f"/api/v1/printer-dashboard/{legacy.id}/spool",
        headers=headers,
        json={"spool_id": 21},
    )
    await client.post(f"{URL}/sync", headers=headers)
    [profile] = (await client.get(URL, headers=headers)).json()["profiles"]

    spools = (
        await client.get("/api/v1/spool-inventory/spools", headers=headers)
    ).json()
    assert spools[0]["profile_id"] == profile["id"]
    assigned = await client.put(
        f"/api/v1/printer-dashboard/{printer.id}/spool",
        headers=headers,
        json={"spool_id": 21},
    )
    assert assigned.json()["tools"][0]["profile_id"] == profile["id"]

    fake_filaman.routes[("GET", "/spools/21")] = FILAMAN_SPOOL
    fake_filaman.routes[("POST", "/spools/21/consumptions")] = {"id": 1}
    jobs = [
        job_for(printer, "a.gcode", filament_used_mm=1000),
        job_for(legacy, "b.gcode", filament_used_mm=1000),
    ]
    db.add_all(jobs)
    await db.commit()
    job_ids = [job.id for job in jobs]
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    for job_id in job_ids:
        async with sessions() as session:
            [entry] = await usage.record_usage(session, job_id)
        assert str(entry.profile_id) == profile["id"]
    db.expire_all()
    for job_id in job_ids:
        stored = await db.get(PrintJob, job_id)
        # 1 m of 1.75 mm at 1.24 g/cm³ = 2.98 g at the profile's 24.99/kg.
        assert stored.filament_usage[0]["profile_id"] == profile["id"]
        assert stored.cost["material_g"] == 2.98
        assert stored.cost["material"] == pytest.approx(2.9826 * 24.99 / 1000, 1e-3)


@pytest.mark.usefixtures("settings")
async def test_local_tool_profile_prices_estimate(client, superuser_token_headers, db):
    from app.modules.printers.models import FilamentType, Printer
    from app.modules.printers.power import costs

    db.add(FilamentType(name="PETG"))
    printer = Printer(name="Core One", provider="prusalink")
    db.add(printer)
    await db.commit()
    printer_id = printer.id
    created = await client.post(
        URL,
        headers=superuser_token_headers,
        json={
            "name": "Prusament PETG",
            "material": "PETG",
            "price_per_kg": 40,
            "density": 1.3,
            "diameter_mm": 2.85,
        },
    )
    profile = created.json()
    path = f"/api/v1/printer-dashboard/{printer_id}/material"
    response = await client.put(
        path,
        headers=superuser_token_headers,
        json={"material": "PETG", "profile_id": profile["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["tools"][0]["profile_id"] == profile["id"]
    # Omitting profile_id keeps it; null clears it.
    kept = await client.put(
        path, headers=superuser_token_headers, json={"material": "PETG"}
    )
    assert kept.json()["tools"][0]["profile_id"] == profile["id"]
    unknown = await client.put(
        path,
        headers=superuser_token_headers,
        json={"material": "PETG", "profile_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert unknown.status_code == 422

    db.expire_all()
    stored = await db.get(Printer, printer_id)
    ctx = await costs.load_context(db)
    # 100 m of 2.85 mm at 1.3 g/cm³ ≈ 829 g; 40/kg from the profile.
    cost = costs.calculate(
        ctx,
        seconds=0,
        usage=[costs.Usage("PETG", None, 100_000, stored.profile_id)],
        power_watts=0,
        hourly_rate=0,
    )
    assert cost.material_g == pytest.approx(829.3, abs=0.5)
    assert cost.material == pytest.approx(cost.material_g * 40 / 1000, abs=0.01)
    # Without the profile: default diameter, PETG density, default price.
    plain = costs.calculate(
        ctx,
        seconds=0,
        usage=[costs.Usage("PETG", None, 100_000)],
        power_watts=0,
        hourly_rate=0,
    )
    assert plain.material_g == pytest.approx(305.4, abs=0.5)
    cleared = await client.put(
        path,
        headers=superuser_token_headers,
        json={"material": "PETG", "profile_id": None},
    )
    assert cleared.json()["tools"][0]["profile_id"] is None

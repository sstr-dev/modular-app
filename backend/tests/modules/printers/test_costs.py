from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.modules.printers.inventory import usage
from app.modules.printers.models import (
    FilamentType,
    Printer,
    PrinterCostSettings,
    PrintFile,
    PrintJob,
)
from app.modules.printers.power import costs
from app.modules.production.models import Dispatch, Part, PartFile, Project

pytestmark = pytest.mark.anyio
SETTINGS = {
    "currency": "CHF",
    "energy_price_per_kwh": 0.25,
    "filament_price_per_kg": 20.0,
    "power_watts": 100.0,
    "hourly_rate": 0.5,
    "filament_diameter_mm": 1.75,
}


def context(**materials) -> costs.CostContext:
    return costs.CostContext(
        settings=PrinterCostSettings(**SETTINGS),
        materials={
            name.lower(): FilamentType(name=name, price_per_kg=price)
            for name, price in materials.items()
        },
    )


def job_for(printer_id, hours: float, **values) -> PrintJob:
    now = get_datetime_utc()
    return PrintJob(
        printer_id=printer_id,
        filename=values.pop("filename", "part.gcode"),
        state=values.pop("state", "completed"),
        started_at=now - timedelta(hours=hours),
        finished_at=now,
        last_observed_at=now,
        print_duration=hours * 3600,
        **values,
    )


def test_calculate_material_energy_machine():
    ctx = context(PETG=30.0)
    cost = costs.calculate(
        ctx,
        seconds=2 * 3600,
        usage=[costs.Usage("PLA", 50), costs.Usage("PETG", 100)],
        power_watts=None,
        hourly_rate=None,
    )
    # 50 g * 20/kg + 100 g * 30/kg; 0.2 kWh * 0.25; 2 h * 0.5
    assert (cost.material_g, cost.material) == (150, 4.0)
    assert (cost.energy_kwh, cost.energy_source, cost.energy) == (
        0.2,
        "estimated",
        0.05,
    )
    assert (cost.machine, cost.total, cost.currency) == (1.0, 5.05, "CHF")

    measured = costs.calculate(
        ctx,
        seconds=3600,
        usage=[],
        power_watts=300,
        hourly_rate=0,
        measured_kwh=0.4,
    )
    assert (measured.energy_source, measured.energy) == ("measured", 0.1)
    assert measured.material is None and measured.total == 0.1


def test_length_converted_with_density():
    ctx = context()
    grams = ctx.grams("PLA", None, 1000)
    # 1 m of 1.75 mm PLA is about 2.98 g.
    assert grams == pytest.approx(2.982, abs=0.01)
    assert ctx.density("Hyper PLA+") == 1.24
    assert ctx.density("PETG-CF") == 1.27
    assert ctx.density("unknown") == costs.DEFAULT_DENSITY


async def test_settings_printer_and_material_prices(
    client, superuser_token_headers, normal_user_token_headers, db
):
    url = "/api/v1/printer-costs"
    headers = superuser_token_headers
    default = (await client.get(f"{url}/settings", headers=headers)).json()
    assert default["currency"] == "EUR"
    assert (
        await client.put(
            f"{url}/settings", headers=normal_user_token_headers, json=SETTINGS
        )
    ).status_code == 403
    saved = await client.put(f"{url}/settings", headers=headers, json=SETTINGS)
    assert saved.status_code == 200 and saved.json() == SETTINGS
    assert (
        await client.put(
            f"{url}/settings", headers=headers, json={**SETTINGS, "currency": "chf"}
        )
    ).status_code == 422

    printer = Printer(name="MK4", provider="prusalink")
    material = FilamentType(name="PETG")
    db.add_all([printer, material])
    await db.commit()
    version = printer.version
    response = await client.put(
        f"{url}/printers/{printer.id}",
        headers=headers,
        json={"power_watts": 80, "hourly_rate": None},
    )
    assert response.json()["power_watts"] == 80
    listed = (await client.get(f"{url}/printers", headers=headers)).json()
    assert listed[0]["name"] == "MK4"
    await db.refresh(printer)
    assert printer.version == version

    response = await client.patch(
        f"/api/v1/filaments/types/{material.id}",
        headers=headers,
        json={"price_per_kg": 30, "density": None},
    )
    assert response.status_code == 200 and response.json()["price_per_kg"] == 30


async def test_cost_snapshot_recalculation_and_estimates(
    client, superuser_token_headers, db, db_engine
):
    headers = superuser_token_headers
    db.add_all(
        [PrinterCostSettings(**SETTINGS), FilamentType(name="PETG", price_per_kg=30)]
    )
    printer = Printer(
        name="K1C",
        provider="moonraker",
        loaded_material="PETG",
        power_watts=200,
    )
    db.add(printer)
    await db.commit()
    printer_id = printer.id
    job = job_for(printer_id, 1, filament_used_mm=10_000)
    db.add(job)
    await db.commit()
    job_id = job.id

    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with sessions() as session:
        await usage.record_usage(session, job_id)
    db.expire_all()
    stored = await db.get(PrintJob, job_id)
    cost = stored.cost
    # ~30.4 g PETG at 30/kg, 0.2 kWh at 0.25, 1 h at 0.5
    assert cost["material"] == pytest.approx(0.912, abs=0.01)
    assert (cost["energy"], cost["machine"], cost["energy_source"]) == (
        0.05,
        0.5,
        "estimated",
    )
    jobs = await client.get(
        f"/api/v1/printer-dashboard/{printer_id}/jobs", headers=headers
    )
    assert jobs.json()["data"][0]["cost"]["total"] == cost["total"]

    # Measured energy (e.g. a smart plug) wins after recalculation.
    stored.energy_kwh = 0.1
    old = job_for(printer_id, 2, filename="old.gcode")
    db.add_all([stored, old])
    await db.commit()
    url = "/api/v1/printer-costs/recalculate"
    assert (await client.post(url, headers=headers)).json() == {
        "updated": 1,
        "measured": 0,
    }
    assert (
        await client.post(url, headers=headers, params={"only_missing": False})
    ).json() == {"updated": 2, "measured": 0}
    db.expire_all()
    stored = await db.get(PrintJob, job_id)
    assert (stored.cost["energy_source"], stored.cost["energy"]) == (
        "measured",
        0.025,
    )

    file = PrintFile(
        filename="bracket.gcode",
        size=1,
        sha256="0" * 64,
        filament_type="PETG",
        estimated_seconds=3600,
        filament_used_g=100,
        parts_per_plate=4,
    )
    db.add(file)
    await db.commit()
    await db.refresh(file)
    listed = (await client.get("/api/v1/print-files/", headers=headers)).json()
    estimate = listed["data"][0]["estimated_cost"]
    # 100 g * 30/kg + 0.1 kWh * 0.25 + 1 h * 0.5
    assert estimate["total"] == pytest.approx(3.525)

    project = Project(name="Brackets")
    db.add(project)
    await db.flush()
    part = Part(project_id=project.id, name="Bracket", target_qty=8)
    db.add(part)
    await db.flush()
    db.add(PartFile(part_id=part.id, file_id=file.id))
    db.add(
        Dispatch(
            part_id=part.id,
            printer_id=printer_id,
            file_id=file.id,
            print_job_id=job_id,
            filename=file.filename,
            parts_per_plate=4,
            status="completed",
            good_qty=3,
        )
    )
    await db.commit()
    detail = (
        await client.get(f"/api/v1/production/projects/{project.id}", headers=headers)
    ).json()
    item = detail["parts"][0]
    assert item["estimated_unit_cost"] == pytest.approx(3.525 / 4, abs=1e-4)
    assert item["actual_cost"] == stored.cost["total"]
    assert item["unit_cost"] == pytest.approx(stored.cost["total"] / 3, abs=1e-4)
    assert detail["estimated_cost"] == pytest.approx(3.525 * 2, abs=0.01)
    assert detail["currency"] == "CHF"
    listed = (await client.get("/api/v1/production/projects", headers=headers)).json()
    assert listed["data"][0]["actual_cost"] == stored.cost["total"]


async def test_all_printer_jobs_with_totals(client, superuser_token_headers, db):
    first = Printer(name="MK4", provider="prusalink", group="Lab")
    second = Printer(name="K1C", provider="moonraker")
    db.add_all([first, second])
    await db.commit()
    first_id, second_id = first.id, second.id
    cost = {
        "currency": "CHF",
        "hours": 1.0,
        "total": 1.5,
        "material_g": 40,
        "energy_kwh": 0.2,
    }
    db.add_all(
        [
            job_for(first_id, 1, filename="a.gcode", cost=cost),
            job_for(first_id, 2, filename="b.gcode", state="failed", cost=cost),
            job_for(second_id, 3, filename="c.gcode"),
        ]
    )
    await db.commit()
    url = "/api/v1/printer-dashboard/jobs"
    body = (await client.get(url, headers=superuser_token_headers)).json()
    assert body["count"] == 3
    assert {item["printer_name"] for item in body["data"]} == {"MK4", "K1C"}
    totals = body["totals"]
    assert (totals["prints"], totals["completed"], totals["failed"]) == (3, 2, 1)
    assert (totals["cost"], totals["energy_kwh"], totals["material_g"]) == (
        3.0,
        0.4,
        80,
    )
    assert (totals["hours"], totals["without_cost"], totals["currency"]) == (
        6,
        1,
        "CHF",
    )
    filtered = await client.get(
        url,
        headers=superuser_token_headers,
        params={"group": "Lab", "state": "failed", "limit": 1},
    )
    body = filtered.json()
    assert body["count"] == 1 and body["data"][0]["filename"] == "b.gcode"
    paged = await client.get(
        url, headers=superuser_token_headers, params={"skip": 2, "limit": 1}
    )
    assert len(paged.json()["data"]) == 1 and paged.json()["totals"]["prints"] == 3

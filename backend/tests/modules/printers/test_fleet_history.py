from datetime import UTC, datetime, timedelta

import pytest

from app.modules.app_settings.models import AppSettings
from app.modules.printers.dashboard import fleet
from app.modules.printers.models import Printer, PrintJob
from tests.modules.printers.test_operations import grant

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


def job(printer, finished, state="completed", **values):
    return PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state=state,
        started_at=finished - timedelta(hours=2),
        finished_at=finished,
        last_observed_at=finished,
        print_duration=7200,
        **values,
    )


def test_month_keys_cross_years():
    assert fleet._months(datetime(2026, 2, 3, tzinfo=UTC), 4) == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
    ]


async def test_monthly_history(client, normal_user_token_headers, db, monkeypatch):
    monkeypatch.setattr(fleet, "get_datetime_utc", lambda: NOW)
    db.add(AppSettings(default_timezone="Europe/Zurich"))
    alpha = Printer(name="Alpha", provider="moonraker", group="A")
    beta = Printer(name="Beta", provider="moonraker", group="B")
    db.add_all([alpha, beta])
    await db.flush()
    cost = {
        "currency": "CHF",
        "hours": 2,
        "total": 1.5,
        "material_g": 30,
        "energy_kwh": 0.2,
    }
    db.add_all(
        [
            job(
                alpha,
                datetime(2026, 11, 2, tzinfo=UTC),
                cost=cost,
                filament_used_mm=5000,
            ),
            job(alpha, datetime(2026, 11, 3, tzinfo=UTC), state="failed"),
            # 23:30 UTC on Sep 30 is October 1 in Zurich.
            job(beta, datetime(2026, 9, 30, 23, 30, tzinfo=UTC), state="cancelled"),
            # Older than the window; unfinished prints are ignored.
            job(alpha, datetime(2025, 1, 5, tzinfo=UTC)),
            PrintJob(
                printer_id=alpha.id,
                filename="running.gcode",
                state="printing",
                started_at=NOW,
                last_observed_at=NOW,
            ),
        ]
    )
    await db.commit()
    await grant(db, "printers:read")
    response = await client.get(
        "/api/v1/printer-dashboard/history",
        headers=normal_user_token_headers,
        params={"months": 3},
    )
    assert response.status_code == 200
    months = response.json()
    assert [month["month"] for month in months] == ["2026-09", "2026-10", "2026-11"]
    assert months[0]["prints"] == 0
    assert months[1] == {**months[1], "prints": 1, "cancelled": 1, "success_rate": None}
    assert {
        key: months[2][key]
        for key in (
            "prints",
            "completed",
            "failed",
            "success_rate",
            "print_hours",
            "filament_m",
            "material_g",
            "energy_kwh",
            "cost",
            "currency",
        )
    } == {
        "prints": 2,
        "completed": 1,
        "failed": 1,
        "success_rate": 0.5,
        "print_hours": 4.0,
        "filament_m": 5.0,
        "material_g": 30,
        "energy_kwh": 0.2,
        "cost": 1.5,
        "currency": "CHF",
    }
    only_b = (
        await client.get(
            "/api/v1/printer-dashboard/history",
            headers=normal_user_token_headers,
            params={"months": 3, "group": "B"},
        )
    ).json()
    assert [month["prints"] for month in only_b] == [0, 1, 0]


async def test_energy_history(client, normal_user_token_headers, db, monkeypatch):
    monkeypatch.setattr(fleet, "get_datetime_utc", lambda: NOW)
    db.add(AppSettings(default_timezone="Europe/Zurich"))
    alpha = Printer(name="Alpha", provider="moonraker", group="A")
    beta = Printer(name="Beta", provider="moonraker", group="B")
    db.add_all([alpha, beta])
    await db.flush()

    def cost(kwh, source, energy):
        return {
            "currency": "CHF",
            "hours": 2,
            "total": energy,
            "energy_kwh": kwh,
            "energy_source": source,
            "energy": energy,
        }

    db.add_all(
        [
            job(
                alpha,
                datetime(2026, 11, 2, tzinfo=UTC),
                cost=cost(0.5, "measured", 0.15),
            ),
            job(
                alpha,
                datetime(2026, 10, 2, tzinfo=UTC),
                cost=cost(0.25, "estimated", 0.075),
            ),
            job(
                beta,
                datetime(2026, 11, 3, tzinfo=UTC),
                cost=cost(1.0, "estimated", 0.3),
            ),
            # Measured but without a cost snapshot yet.
            job(beta, datetime(2026, 11, 4, tzinfo=UTC), energy_kwh=0.5),
            # No energy information at all.
            job(alpha, datetime(2026, 11, 5, tzinfo=UTC)),
            # Outside the window.
            job(alpha, datetime(2025, 1, 5, tzinfo=UTC), cost=cost(9, "measured", 3)),
        ]
    )
    await db.commit()
    await grant(db, "printers:read")
    response = await client.get(
        "/api/v1/printer-dashboard/energy-history",
        headers=normal_user_token_headers,
        params={"months": 3},
    )
    assert response.status_code == 200
    data = response.json()
    a, b = str(alpha.id), str(beta.id)
    assert [month["month"] for month in data["months"]] == [
        "2026-09",
        "2026-10",
        "2026-11",
    ]
    assert [month["printers"] for month in data["months"]] == [
        {},
        {a: 0.25},
        {a: 0.5, b: 1.5},
    ]
    assert [p["name"] for p in data["printers"]] == ["Beta", "Alpha"]
    assert data["printers"][0] == {
        "id": b,
        "name": "Beta",
        "prints": 2,
        "energy_kwh": 1.5,
        "measured_kwh": 0.5,
        "estimated_kwh": 1.0,
        "energy_cost": 0.3,
    }
    assert data["printers"][1]["measured_kwh"] == 0.5
    assert data["printers"][1]["estimated_kwh"] == 0.25
    assert data["total_kwh"] == 2.25
    assert data["energy_cost"] == 0.53
    assert data["currency"] == "CHF"
    assert data["without_energy"] == 1
    only_a = (
        await client.get(
            "/api/v1/printer-dashboard/energy-history",
            headers=normal_user_token_headers,
            params={"months": 3, "group": "A"},
        )
    ).json()
    assert [p["name"] for p in only_a["printers"]] == ["Alpha"]

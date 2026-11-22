import csv
import io
from datetime import timedelta

import pytest

from app.core.datetime import get_datetime_utc
from app.modules.printers import importer
from app.modules.printers.models import FilamentColor, FilamentType, Printer, PrintJob
from app.modules.production.models import Part, Project
from tests.modules.printers.test_operations import grant

pytestmark = pytest.mark.anyio
BASE = "/api/v1/printer-export"


def rows(response) -> list[dict[str, str]]:
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:])))


async def test_export_printers_without_credentials_round_trips(
    client, superuser_token_headers, normal_user_token_headers, db
):
    db.add(
        Printer(
            name="Alpha",
            provider="moonraker",
            provider_variant="creality",
            group="Farm",
            tool_count=2,
            provider_parms={"url": "http://10.0.0.5", "api_key": "secret"},
        )
    )
    db.add(Printer(name="=cmd", provider="octoprint"))
    await db.commit()
    assert (
        await client.get(f"{BASE}/printers.csv", headers=normal_user_token_headers)
    ).status_code == 403
    response = await client.get(f"{BASE}/printers.csv", headers=superuser_token_headers)
    exported = rows(response)
    assert "secret" not in response.text
    alpha = exported[1]
    assert {key: alpha[key] for key in ("name", "group", "url", "tool_count")} == {
        "name": "Alpha",
        "group": "Farm",
        "url": "http://10.0.0.5",
        "tool_count": "2",
    }
    # Spreadsheet formulas are neutralized.
    assert exported[0]["name"] == "'=cmd"
    # The import reads the export back (existing names are skipped).
    parsed = importer.parse_rows(response.content)
    assert importer.to_printer(parsed[1][1]).provider_parms == {
        "url": "http://10.0.0.5"
    }


async def test_export_print_jobs_with_filters_and_costs(
    client, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="moonraker")
    other = Printer(name="Beta", provider="moonraker")
    db.add_all([printer, other])
    await db.flush()
    now = get_datetime_utc()
    db.add_all(
        [
            PrintJob(
                printer_id=printer.id,
                filename="bracket.gcode",
                state="completed",
                started_at=now - timedelta(hours=3),
                finished_at=now - timedelta(hours=1),
                last_observed_at=now,
                print_duration=7200,
                cost={
                    "currency": "CHF",
                    "hours": 2,
                    "material_g": 40,
                    "material": 0.8,
                    "energy_kwh": 0.2,
                    "energy_source": "measured",
                    "energy": 0.05,
                    "machine": 1.0,
                    "total": 1.85,
                },
            ),
            PrintJob(
                printer_id=other.id,
                filename="gear.gcode",
                state="failed",
                started_at=now - timedelta(hours=2),
                last_observed_at=now,
            ),
        ]
    )
    await db.commit()
    url = f"{BASE}/print-jobs.csv"
    assert (await client.get(url, headers=normal_user_token_headers)).status_code == 403
    await grant(db, "printers:read", "printers:details")
    exported = rows(await client.get(url, headers=normal_user_token_headers))
    assert [row["filename"] for row in exported] == ["gear.gcode", "bracket.gcode"]
    bracket = exported[1]
    assert {
        key: bracket[key]
        for key in (
            "printer",
            "state",
            "print_hours",
            "material_g",
            "energy_source",
            "total_cost",
            "currency",
        )
    } == {
        "printer": "Alpha",
        "state": "completed",
        "print_hours": "2.0",
        "material_g": "40",
        "energy_source": "measured",
        "total_cost": "1.85",
        "currency": "CHF",
    }
    assert exported[0]["total_cost"] == ""
    filtered = rows(
        await client.get(
            url, headers=normal_user_token_headers, params={"state": "completed"}
        )
    )
    assert [row["filename"] for row in filtered] == ["bracket.gcode"]


async def test_export_filaments_and_projects(client, normal_user_token_headers, db):
    pla = FilamentType(name="PLA", price_per_kg=20)
    petg = FilamentType(name="PETG")
    db.add_all([pla, petg])
    await db.flush()
    db.add(FilamentColor(type_id=pla.id, name="Black", hex_color="#000000"))
    project = Project(name="Brackets")
    db.add(project)
    await db.flush()
    db.add(Part(project_id=project.id, name="Left", target_qty=10))
    db.add(Project(name="Empty"))
    await db.commit()
    await grant(db, "printers:read")

    filaments = rows(
        await client.get(f"{BASE}/filaments.csv", headers=normal_user_token_headers)
    )
    assert [(row["material"], row["color"]) for row in filaments] == [
        ("PETG", ""),
        ("PLA", "Black"),
    ]
    assert filaments[1]["price_per_kg"] == "20.0"

    projects = rows(
        await client.get(f"{BASE}/projects.csv", headers=normal_user_token_headers)
    )
    by_name = {row["project"]: row for row in projects}
    assert by_name["Brackets"]["part"] == "Left"
    assert by_name["Brackets"]["target_qty"] == "10"
    assert by_name["Empty"]["part"] == ""

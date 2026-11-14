from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.modules.printers.models import Printer, PrintJob

pytestmark = pytest.mark.anyio
URL = "/api/v1/printers/import-history"


async def upload(client, headers, text, dry_run=True):
    return await client.post(
        URL,
        headers=headers,
        params={"dry_run": dry_run},
        files={"file": ("history.csv", text.encode(), "text/csv")},
    )


async def test_import_validates_skips_and_creates(
    client, superuser_token_headers, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="octoprint", loaded_material="PLA")
    db.add(printer)
    await db.flush()
    started = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="gcodes/clip.gcode",
            state="completed",
            started_at=started,
            last_observed_at=started,
        )
    )
    await db.commit()
    printer_id = printer.id
    csv = (
        "printer;filename;started_at;finished_at;state;print_hours;material_g\n"
        # Already recorded (same file name, start within two minutes).
        "alpha;Clip.gcode;2026-11-01T10:01:00Z;;completed;1;\n"
        "Alpha;bracket.gcode;2026-11-02 08:00;2026-11-02 10:30;success;;42,5\n"
        "Alpha;bracket.gcode;2026-11-02T08:00:30+00:00;;failed;0.5;\n"
        "Beta;x.gcode;2026-11-02T08:00:00Z;;completed;;\n"
        "Alpha;y.gcode;yesterday;;completed;;\n"
        "Alpha;z.gcode;2026-11-03T08:00:00Z;;running;;\n"
    )
    assert (await upload(client, normal_user_token_headers, csv)).status_code in (
        401,
        403,
    )
    check = (await upload(client, superuser_token_headers, csv)).json()
    assert [(row["row"], row["status"]) for row in check["rows"]] == [
        (2, "exists"),
        (3, "ready"),
        (4, "exists"),  # duplicate within the file
        (5, "invalid"),
        (6, "invalid"),
        (7, "invalid"),
    ]
    assert check["rows"][3]["error"] == "Unknown printer: Beta"
    assert "ISO" in check["rows"][4]["error"]
    assert check["created"] == 0
    assert len((await db.exec(select(PrintJob))).all()) == 1

    done = (await upload(client, superuser_token_headers, csv, dry_run=False)).json()
    assert done["created"] == 1
    db.expire_all()
    job = (
        await db.exec(select(PrintJob).where(PrintJob.filename == "bracket.gcode"))
    ).one()
    assert job.printer_id == printer_id and job.state == "completed"
    assert job.print_duration == 9000 and job.usage_recorded_at is not None
    [usage] = job.filament_usage
    assert (usage["tool"], usage["material"], usage["used_g"]) == (0, "PLA", 42.5)
    assert job.cost and job.cost["material_g"] == 42.5


async def test_export_round_trip_is_skipped(client, superuser_token_headers, db):
    printer = Printer(name="Alpha", provider="prusalink")
    db.add(printer)
    await db.flush()
    started = datetime.now(UTC) - timedelta(days=1)
    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="a.gcode",
            state="completed",
            started_at=started,
            finished_at=started + timedelta(hours=1),
            last_observed_at=started,
        )
    )
    await db.commit()
    export = await client.get(
        "/api/v1/printer-export/print-jobs.csv", headers=superuser_token_headers
    )
    assert export.status_code == 200
    result = (
        await upload(client, superuser_token_headers, export.text, dry_run=False)
    ).json()
    assert [row["status"] for row in result["rows"]] == ["exists"]

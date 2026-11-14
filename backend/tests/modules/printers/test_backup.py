import pytest
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.modules.printers.models import (
    FilamentColor,
    FilamentType,
    Printer,
    PrinterLogEntry,
    PrintJob,
)

pytestmark = pytest.mark.anyio
BASE = "/api/v1/printer-backup"


async def test_backup_export_and_additive_restore(
    client, superuser_token_headers, normal_user_token_headers, db
):
    headers = superuser_token_headers
    pla = FilamentType(name="PLA")
    printer = Printer(
        name="Alpha",
        provider="moonraker",
        provider_parms={"url": "http://alpha:7125", "api_key": "secret-key"},
        loaded_material="PLA",
    )
    db.add_all([pla, printer])
    await db.flush()
    now = get_datetime_utc()
    db.add_all(
        [
            FilamentColor(type_id=pla.id, name="Red", hex_color="#FF0000"),
            PrintJob(
                printer_id=printer.id,
                filename="a.gcode",
                state="completed",
                started_at=now,
                last_observed_at=now,
            ),
            PrinterLogEntry(printer_id=printer.id, kind="note", note="hello"),
        ]
    )
    await db.commit()

    assert (
        await client.get(BASE + "/", headers=normal_user_token_headers)
    ).status_code == 403
    plain = await client.get(BASE + "/", headers=headers)
    assert plain.status_code == 200 and "secret-key" not in plain.text
    backup = plain.json()
    assert backup["printers"][0]["provider_parms"] == {"url": "http://alpha:7125"}
    assert len(backup["print_jobs"]) == 1 and len(backup["filament_colors"]) == 1
    full = (
        await client.get(
            BASE + "/", headers=headers, params={"include_credentials": True}
        )
    ).json()
    assert full["printers"][0]["provider_parms"]["api_key"] == "secret-key"

    # Existing records are skipped by default.
    again = await client.post(BASE + "/restore", headers=headers, json=backup)
    assert again.json()["tables"]["printers"] == {
        "created": 0,
        "updated": 0,
        "skipped": 1,
    }

    # Restore into an empty printer domain recreates everything.
    for model in (PrinterLogEntry, PrintJob, Printer, FilamentColor, FilamentType):
        for row in (await db.exec(select(model))).all():
            await db.delete(row)
    await db.commit()
    restored = await client.post(BASE + "/restore", headers=headers, json=full)
    assert restored.status_code == 200
    assert {
        key: value["created"] for key, value in restored.json()["tables"].items()
    } == {
        "cost_settings": 0,
        "filament_types": 1,
        "filament_colors": 1,
        "printers": 1,
        "print_jobs": 1,
        "printer_log": 1,
        "print_files": 0,
    }
    db.expire_all()
    stored = (await db.exec(select(Printer))).one()
    assert stored.provider_parms["api_key"] == "secret-key"
    assert stored.loaded_material == "PLA" and stored.version == 1

    # Overwrite updates operational fields but never connection settings.
    backup["printers"][0].update(name="Renamed", provider_parms={"url": "http://evil"})
    updated = await client.post(
        BASE + "/restore", headers=headers, json=backup, params={"overwrite": True}
    )
    assert updated.json()["tables"]["printers"]["updated"] == 1
    db.expire_all()
    stored = (await db.exec(select(Printer))).one()
    assert stored.name == "Renamed"
    assert stored.provider_parms["url"] == "http://alpha:7125"

    bad = dict(backup, format="other")
    assert (
        await client.post(BASE + "/restore", headers=headers, json=bad)
    ).status_code == 422


async def test_restore_maps_legacy_spoolman_fields(client, superuser_token_headers, db):
    """Backups from before multi-tool support carry one Spoolman spool."""
    headers = superuser_token_headers
    printer = Printer(name="Old", provider="moonraker", tool_count=3)
    printer.set_tool(2, material="PETG")
    db.add(printer)
    await db.commit()
    backup = (await client.get(BASE + "/", headers=headers)).json()
    entry = backup["printers"][0]
    assert entry["tool_count"] == 3 and entry["tool_slots"] == {
        "2": {"material": "PETG"}
    }
    for key in ("spool_provider", "spool_id", "tool_slots"):
        entry.pop(key)
    entry["spoolman_spool_id"] = 7
    finished = get_datetime_utc().isoformat()
    backup["print_jobs"] = [
        {
            "id": "5f0c4e8e-4c35-4c55-9b36-1f6e9b3f2a10",
            "printer_id": entry["id"],
            "filename": "a.gcode",
            "state": "completed",
            "started_at": finished,
            "finished_at": finished,
            "last_observed_at": finished,
            "filament_used_mm": 12.5,
            "spoolman_spool_id": 7,
            "spoolman_reported_mm": 12.5,
        }
    ]
    restored = await client.post(
        BASE + "/restore", headers=headers, json=backup, params={"overwrite": True}
    )
    assert restored.status_code == 200
    tables = restored.json()["tables"]
    assert tables["printers"]["updated"] == 1 and tables["print_jobs"]["created"] == 1
    db.expire_all()
    stored = (await db.exec(select(Printer))).one()
    assert (stored.spool_provider, stored.spool_id) == ("spoolman", 7)
    job = (await db.exec(select(PrintJob))).one()
    assert job.usage_recorded_at is not None
    assert job.filament_usage[0]["spool_id"] == 7 and job.filament_usage[0]["reported"]

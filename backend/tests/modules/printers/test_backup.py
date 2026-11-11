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

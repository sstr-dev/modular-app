import pytest
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.modules.assets.models import Asset, AssetType
from app.modules.maintenance.models import MaintenanceTask
from app.modules.printers.models import (
    FilamentColor,
    FilamentProfile,
    FilamentType,
    LocalSpool,
    Printer,
    PrinterLogEntry,
    PrintJob,
    SpoolThreshold,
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
    fan_type = AssetType(key="fan", name="Fan")
    db.add_all([pla, printer, fan_type])
    await db.flush()
    fan = Asset(type_id=fan_type.id, name="Fan")
    db.add(fan)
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
            MaintenanceTask(printer_id=printer.id, name="Belts", interval_days=30),
            # Asset tasks are not part of the printer backup.
            MaintenanceTask(asset_id=fan.id, name="Filter", interval_days=30),
            SpoolThreshold(provider="spoolman", spool_id=7, low_stock_g=300),
            FilamentProfile(name="Galaxy Black", material="PLA", drying_temp=50),
            LocalSpool(name="Shelf spool", material="PLA", remaining_weight=420),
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
    assert [task["name"] for task in backup["maintenance_tasks"]] == ["Belts"]
    full = (
        await client.get(
            BASE + "/", headers=headers, params={"include_credentials": True}
        )
    ).json()
    assert full["printers"][0]["provider_parms"]["api_key"] == "secret-key"

    # Existing records are skipped by default.
    again = await client.post(BASE + "/restore", headers=headers, json=backup)
    assert again.json()["tables"]["spool_thresholds"]["skipped"] == 1
    assert again.json()["tables"]["printers"] == {
        "created": 0,
        "updated": 0,
        "skipped": 1,
    }

    # Restore into an empty printer domain recreates everything.
    for model in (
        LocalSpool,
        FilamentProfile,
        SpoolThreshold,
        PrinterLogEntry,
        MaintenanceTask,
        PrintJob,
        Printer,
        FilamentColor,
        FilamentType,
    ):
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
        "filament_profiles": 1,
        "local_spools": 1,
        "printers": 1,
        "print_jobs": 1,
        "print_media": 0,
        "printer_log": 1,
        "maintenance_tasks": 1,
        "print_files": 0,
        "spool_thresholds": 1,
        "tag_bindings": 0,
        "nfc_readers": 0,
        "production_projects": 0,
        "production_parts": 0,
        "production_part_files": 0,
        "production_dispatches": 0,
    }
    db.expire_all()
    stored = (await db.exec(select(Printer))).one()
    assert stored.provider_parms["api_key"] == "secret-key"
    assert stored.loaded_material == "PLA" and stored.version == 1
    spool = (await db.exec(select(LocalSpool))).one()
    assert (spool.name, spool.remaining_weight) == ("Shelf spool", 420)

    # Overwrite updates operational fields but never connection settings.
    backup["printers"][0].update(name="Renamed", provider_parms={"url": "http://evil"})
    updated = await client.post(
        BASE + "/restore", headers=headers, json=backup, params={"overwrite": True}
    )
    assert updated.json()["tables"]["printers"]["updated"] == 1
    db.expire_all()
    stored = (await db.exec(select(Printer))).one()
    assert stored.name == "Renamed"
    assert (await db.get(SpoolThreshold, ("spoolman", 7))).low_stock_g == 300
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


async def test_archive_with_file_contents(
    client, superuser_token_headers, db, blob_storage
):
    import hashlib
    import io
    import zipfile

    from app.modules.printers.models import PrintFile

    headers = superuser_token_headers
    content = b"; generated by PrusaSlicer\nG28\n"
    upload = await client.post(
        "/api/v1/print-files/",
        headers=headers,
        files={"file": ("a.gcode", content, "text/plain")},
    )
    sha256 = upload.json()["sha256"]
    assert sha256 == hashlib.sha256(content).hexdigest()
    gone = PrintFile(filename="gone.gcode", size=1, sha256="b" * 64)
    db.add(gone)
    await db.commit()

    response = await client.get(BASE + "/archive", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.read(f"files/print-files/{sha256}") == content
    index = archive.read("backup.json").decode()
    assert '"missing_files": [\n    "' + "b" * 64 in index
    assert list((blob_storage / ".staging").iterdir()) == []

    # Restore into an empty store and database.
    for row in (await db.exec(select(PrintFile))).all():
        await db.delete(row)
    await db.commit()
    blob = blob_storage / "print-files" / sha256[:2] / sha256
    blob.unlink()
    restored = await client.post(
        BASE + "/archive/restore",
        headers=headers,
        files={"file": ("backup.zip", response.content, "application/zip")},
    )
    assert restored.status_code == 200
    body = restored.json()
    assert body["files"] == {"created": 1, "updated": 0, "skipped": 0}
    assert body["tables"]["print_files"]["created"] == 2
    assert body["missing_files"] == 1
    assert blob.read_bytes() == content

    # A tampered file is rejected before anything is restored.
    tampered = io.BytesIO()
    with zipfile.ZipFile(tampered, "w") as target:
        target.writestr("backup.json", archive.read("backup.json"))
        target.writestr(f"files/print-files/{'c' * 64}", b"evil")
    bad = await client.post(
        BASE + "/archive/restore",
        headers=headers,
        files={"file": ("bad.zip", tampered.getvalue(), "application/zip")},
    )
    assert bad.status_code == 422 and "Corrupt" in bad.json()["detail"]
    not_zip = await client.post(
        BASE + "/archive/restore",
        headers=headers,
        files={"file": ("x.zip", b"nope", "application/zip")},
    )
    assert not_zip.status_code == 422


async def test_production_roundtrip(client, superuser_token_headers, db):
    from app.modules.printers.backup import TABLES
    from app.modules.printers.models import PrintFile
    from app.modules.production.models import Dispatch, Part, PartFile, Project

    printer = Printer(name="Production", provider="moonraker")
    file = PrintFile(filename="part.gcode", size=1, sha256="a" * 64)
    project = Project(name="Batch")
    db.add_all([printer, file, project])
    await db.flush()
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer.id,
        filename=file.filename,
        state="completed",
        started_at=now,
        last_observed_at=now,
    )
    part = Part(project_id=project.id, name="Part", target_qty=3)
    db.add_all([part, job])
    await db.flush()
    db.add_all(
        [
            PartFile(part_id=part.id, file_id=file.id),
            Dispatch(
                part_id=part.id,
                printer_id=printer.id,
                file_id=file.id,
                print_job_id=job.id,
                filename=file.filename,
                parts_per_plate=1,
            ),
        ]
    )
    await db.commit()
    headers = superuser_token_headers
    backup = (await client.get(BASE + "/", headers=headers)).json()
    keys = [key for key in TABLES if key.startswith("production_")]
    assert all(len(backup[key]) == 1 for key in keys)
    for model in reversed(TABLES.values()):
        for row in (await db.exec(select(model))).all():
            await db.delete(row)
        await db.flush()
    await db.commit()
    db.expunge_all()
    for mode in ("created", "skipped", "updated"):
        response = await client.post(
            BASE + "/restore",
            headers=headers,
            json=backup,
            params={"overwrite": mode == "updated"},
        )
        assert response.status_code == 200, response.text
        assert all(response.json()["tables"][key][mode] == 1 for key in keys)
    restored = (await db.exec(select(Dispatch))).one()
    assert str(restored.file_id) == backup["print_files"][0]["id"]
    assert str(restored.print_job_id) == backup["print_jobs"][0]["id"]
    # Version 1 backups created before production support remain accepted.
    for key in keys:
        backup.pop(key)
    response = await client.post(BASE + "/restore", headers=headers, json=backup)
    assert response.status_code == 200
    assert all(
        response.json()["tables"][key] == {"created": 0, "updated": 0, "skipped": 0}
        for key in keys
    )

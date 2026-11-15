import pytest
from sqlmodel import select

from app.modules.audit.models import AuditLog
from app.modules.printers.inventory import usage
from app.modules.printers.models import (
    FilamentProfile,
    LocalSpool,
    Printer,
    PrinterLogEntry,
    PrintJob,
    TagBinding,
)
from tests.modules.printers.test_inventory import completed, grant, job_for, recorder

pytestmark = pytest.mark.anyio
URL = "/api/v1/spool-inventory"


async def _profile(db, **values) -> FilamentProfile:
    profile = FilamentProfile(
        name="Galaxy Black",
        manufacturer="Prusament",
        material="PLA",
        color_hex="#222222",
        diameter_mm=1.75,
        density=1.24,
        filament_weight_g=1000,
        spool_weight_g=200,
        **values,
    )
    db.add(profile)
    await db.commit()
    return profile


async def test_local_spools_inherit_from_profile(
    client, normal_user_token_headers, superuser_token_headers, db, settings
):
    del settings
    await grant(db, "printers:read", "printers:operate")
    headers = normal_user_token_headers
    profile = await _profile(db)
    status = (await client.get(f"{URL}/status", headers=headers)).json()
    assert status["provider"] == "local" and status["reachable"] is True

    created = await client.post(
        f"{URL}/local-spools",
        headers=headers,
        json={"profile_id": str(profile.id), "location": " Shelf A "},
    )
    assert created.status_code == 201, created.text
    spool = created.json()
    assert {
        key: spool[key]
        for key in (
            "name",
            "vendor",
            "material",
            "color_hex",
            "initial_weight",
            "remaining_weight",
            "spool_weight",
            "location",
            "profile_id",
            "filament_id",
        )
    } == {
        "name": "Galaxy Black",
        "vendor": "Prusament",
        "material": "PLA",
        "color_hex": "#222222",
        "initial_weight": 1000,
        "remaining_weight": 1000,  # a new spool starts full
        "spool_weight": 200,
        "location": "Shelf A",
        "profile_id": str(profile.id),
        "filament_id": str(profile.id),
    }
    # Only own values are stored; profile changes reach the spool.
    assert spool["stored"]["name"] is None
    assert (spool["status"], spool["status_label"]) == ("new", "New")
    profile.name = "Galaxy Black v2"
    db.add(profile)
    await db.commit()
    listed = (await client.get(f"{URL}/spools", headers=headers)).json()
    assert [(item["id"], item["name"]) for item in listed] == [
        (spool["id"], "Galaxy Black v2")
    ]

    # Own values win; archiving hides the spool from selection.
    updated = await client.put(
        f"{URL}/local-spools/{spool['id']}",
        headers=headers,
        json={**spool["stored"], "name": "Black #2", "remaining_weight": 50},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Black #2"
    assert updated.json()["low_stock"] is True  # default threshold 100 g
    archived = await client.put(
        f"{URL}/local-spools/{spool['id']}",
        headers=headers,
        json={**updated.json()["stored"], "status": "archived"},
    )
    assert archived.json()["status"] == "archived"
    assert (await client.get(f"{URL}/spools", headers=headers)).json() == []
    every = await client.get(
        f"{URL}/local-spools", headers=headers, params={"archived": True}
    )
    assert [item["id"] for item in every.json()] == [spool["id"]]

    bad = await client.post(
        f"{URL}/local-spools", headers=headers, json={"color_hex": "nope"}
    )
    assert bad.status_code == 422
    missing = await client.post(
        f"{URL}/local-spools",
        headers=headers,
        json={"profile_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert missing.status_code == 404
    # The profiles are the catalogue: nothing to import.
    assert (
        await client.post(f"{URL}/import-filaments", headers=headers)
    ).status_code in (403, 409)

    # A profile in use by local spools cannot be deleted.
    in_use = await client.delete(
        f"/api/v1/filament-profiles/{profile.id}", headers=superuser_token_headers
    )
    assert in_use.status_code == 409 and "local spool" in in_use.json()["detail"]
    deleted = await client.delete(f"{URL}/local-spools/{spool['id']}", headers=headers)
    assert deleted.status_code == 204
    assert await db.get(LocalSpool, spool["id"]) is None
    actions = [row.action for row in (await db.exec(select(AuditLog))).all()]
    assert "inventory.spool_created" in actions
    assert "inventory.spool_deleted" in actions


async def test_local_usage_weighing_and_tags(
    client, normal_user_token_headers, db, db_engine, settings
):
    del settings
    await grant(db, "printers:read", "printers:operate", "printers:details")
    headers = normal_user_token_headers
    profile = await _profile(db)
    spool = LocalSpool(profile_id=profile.id, remaining_weight=500)
    bare = LocalSpool(name="Unknown", material="PETG", remaining_weight=300)
    printer = Printer(name="K1C", provider="moonraker")
    db.add_all([spool, bare, printer])
    await db.commit()
    spool_id, bare_id, printer_id = spool.id, bare.id, printer.id

    path = f"/api/v1/printer-dashboard/{printer_id}/spool"
    assigned = await client.put(path, headers=headers, json={"spool_id": spool_id})
    assert assigned.status_code == 200, assigned.text
    tool = assigned.json()["tools"][0]
    assert (tool["spool_provider"], tool["spool_id"]) == ("local", spool_id)
    assert tool["profile_id"] == str(profile.id)

    # Lengths become grams with the profile's diameter and density.
    job = job_for(printer, "part.gcode", filament_used_mm=10_000)
    db.add(job)
    await db.commit()
    job_id = job.id
    bus, sessions, recording = recorder(db_engine)
    await bus.emit("printers.print_completed", completed(job, printer))
    recording.close()
    db.expire_all()
    stored = await db.get(PrintJob, job_id)
    assert stored.filament_usage[0]["reported"] is True
    booked = await db.get(LocalSpool, spool_id)
    # 10 m of 1.75 mm PLA (1.24 g/cm³) is 29.83 g.
    assert booked.remaining_weight == pytest.approx(470.17, abs=0.01)
    notes = [e.note for e in (await db.exec(select(PrinterLogEntry))).all()]
    assert f"Spool: Local inventory #{spool_id} Prusament PLA Galaxy Black" in notes

    # The first booked print puts the new spool in use.
    assert booked.status == "active"

    # Without density a length cannot be booked: the entry stays pending.
    await client.put(path, headers=headers, json={"spool_id": bare_id})
    second = job_for(await db.get(Printer, printer_id), "b.gcode", filament_used_mm=100)
    db.add(second)
    await db.commit()
    second_id = second.id
    async with sessions() as session:
        result = await usage.record_usage(session, second_id)
    assert result[0].reported is False and "density" in result[0].error
    pending = (await client.get(f"{URL}/pending-usage", headers=headers)).json()
    assert [item["spool_id"] for item in pending] == [bare_id]

    # Weighing: gross minus the profile's empty spool weight.
    preview = await client.post(
        f"{URL}/spools/{spool_id}/measurement",
        headers=headers,
        json={"gross_weight_g": 650},
    )
    assert preview.json()["remaining_after_g"] == 450
    applied = await client.post(
        f"{URL}/spools/{spool_id}/measurement",
        headers=headers,
        json={"gross_weight_g": 650, "apply": True},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["spool"]["remaining_weight"] == 450
    no_tare = await client.post(
        f"{URL}/spools/{bare_id}/measurement",
        headers=headers,
        json={"gross_weight_g": 650, "apply": True},
    )
    assert no_tare.status_code == 422

    # NFC tags bind to local spools through the binding table.
    tag = await client.put(
        "/api/v1/nfc/tags/04A1B2C3D4E5F6",
        headers=headers,
        json={"spool_id": spool_id},
    )
    assert tag.status_code == 200, tag.text
    assert tag.json()["spool"]["id"] == spool_id
    binding = await db.get(TagBinding, "04A1B2C3D4E5F6")
    assert (binding.provider, binding.spool_id) == ("local", spool_id)


async def test_external_inventory_takes_precedence(
    client, normal_user_token_headers, db, fake
):
    del fake
    await grant(db, "printers:read", "printers:operate")
    headers = normal_user_token_headers
    db.add(LocalSpool(name="Local only", material="PLA", remaining_weight=10))
    await db.commit()
    status = (await client.get(f"{URL}/status", headers=headers)).json()
    assert status["provider"] == "spoolman"
    names = [
        item["name"]
        for item in (await client.get(f"{URL}/spools", headers=headers)).json()
    ]
    assert "Local only" not in names
    refused = await client.post(
        f"{URL}/local-spools", headers=headers, json={"name": "New"}
    )
    assert refused.status_code == 409
    assert "Spoolman" in refused.json()["detail"]


async def test_spool_status(client, normal_user_token_headers, db, settings):
    del settings
    await grant(db, "printers:read", "printers:operate")
    headers = normal_user_token_headers
    spool = LocalSpool(name="Dryer", material="PETG", remaining_weight=300)
    db.add(spool)
    await db.commit()
    spool_id = spool.id
    statuses = (await client.get(f"{URL}/statuses", headers=headers)).json()
    assert [item["key"] for item in statuses] == [
        "new",
        "opened",
        "drying",
        "active",
        "empty",
        "archived",
    ]
    path = f"{URL}/spools/{spool_id}/status"
    drying = await client.put(path, headers=headers, json={"status": "drying"})
    assert drying.status_code == 200, drying.text
    assert drying.json()["status_label"] == "Drying"
    bad = await client.put(path, headers=headers, json={"status": "lost"})
    assert bad.status_code == 422
    # Archived spools leave the selection list.
    await client.put(path, headers=headers, json={"status": "archived"})
    assert (await client.get(f"{URL}/spools", headers=headers)).json() == []
    actions = [row.action for row in (await db.exec(select(AuditLog))).all()]
    assert actions.count("inventory.spool_status") == 2

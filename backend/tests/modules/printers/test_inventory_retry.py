from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.modules.printers.backup import without_auto_retry
from app.modules.printers.inventory import usage
from app.modules.printers.models import (
    FilamentProfile,
    LocalSpool,
    Printer,
    PrinterLogEntry,
    PrintJob,
    SpoolThreshold,
    TagBinding,
)
from tests.modules.printers.inventory_data import FILAMAN_SPOOL
from tests.modules.printers.test_inventory import job_for

pytestmark = pytest.mark.anyio
URL = "/api/v1/spool-inventory"


async def _printer(db, provider: str, spool_id: int) -> Printer:
    printer = Printer(
        name="MK4", provider="prusalink", spool_provider=provider, spool_id=spool_id
    )
    db.add(printer)
    await db.commit()
    return printer


async def _entry(db, job_id):
    db.expire_all()
    return (await db.get(PrintJob, job_id)).filament_usage[0]


def _later(monkeypatch, minutes: float) -> None:
    moment = get_datetime_utc() + timedelta(minutes=minutes)
    monkeypatch.setattr(usage, "get_datetime_utc", lambda: moment)


async def test_filaman_retry_checks_marker(
    client, superuser_token_headers, db, fake_filaman, settings, monkeypatch
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    printer = await _printer(db, "filaman", 21)
    printer_id = printer.id
    job = job_for(printer, "a.gcode", filament_used_mm=1000)
    db.add(job)
    await db.commit()
    job_id = job.id
    marker = usage.booking_marker(job_id, 0)

    # A timeout after sending: the booking may have arrived.
    fake_filaman.timeout = True
    await usage.record_usage(db, job_id)
    entry = await _entry(db, job_id)
    assert (entry["reported"], entry["uncertain"], entry["attempts"]) == (
        False,
        True,
        1,
    )
    pending = (
        await client.get(f"{URL}/pending-usage", headers=superuser_token_headers)
    ).json()
    assert pending[0]["uncertain"] is True and pending[0]["next_retry_at"]
    spools = (await client.get(f"{URL}/spools", headers=superuser_token_headers)).json()
    assert (spools[0]["pending_count"], spools[0]["pending_g"]) == (1, 3.0)
    status = (await client.get(f"{URL}/status", headers=superuser_token_headers)).json()
    assert status["pending_usage"] == 1

    # Not due yet: nothing happens.
    fake_filaman.timeout = False
    assert await usage.retry_pending(db) == 0
    # Due: FilaMan already has it (marker in an event note), nothing is sent.
    fake_filaman.routes[("GET", "/spools/21/events")] = {
        "items": [{"id": 9, "note": f"a.gcode (T0) on MK4 {marker}"}],
        "total": 1,
    }
    _later(monkeypatch, 6)
    assert await usage.retry_pending(db) == 1
    assert len(fake_filaman.writes()) == 1  # only the first, timed-out attempt
    entry = await _entry(db, job_id)
    assert (entry["reported"], entry["error"], entry["uncertain"]) == (
        True,
        None,
        False,
    )
    notes = [row.note for row in (await db.exec(select(PrinterLogEntry))).all()]
    assert any("was already in FilaMan" in note for note in notes)

    # Without the marker in FilaMan the retry books it once.
    second = job_for(
        await db.get(Printer, printer_id), "b.gcode", filament_used_mm=1000
    )
    db.add(second)
    await db.commit()
    second_id = second.id
    fake_filaman.timeout = True
    await usage.record_usage(db, second_id)
    fake_filaman.timeout = False
    fake_filaman.routes[("GET", "/spools/21/events")] = {"items": [], "total": 0}
    _later(monkeypatch, 20)
    assert await usage.retry_pending(db) == 1
    notes = [call[2]["json"]["note"] for call in fake_filaman.writes()]
    assert notes[-1].endswith(usage.booking_marker(second_id, 0))
    assert len(notes) == 3


async def test_spoolman_uncertain_needs_manual_retry(
    client, superuser_token_headers, db, fake, monkeypatch
):
    headers = superuser_token_headers
    printer = await _printer(db, "spoolman", 7)
    job = job_for(printer, "a.gcode", filament_used_mm=100)
    db.add(job)
    await db.commit()
    job_id = job.id
    fake.timeout = True
    await usage.record_usage(db, job_id)
    fake.timeout = False
    pending = (await client.get(f"{URL}/pending-usage", headers=headers)).json()
    assert pending[0]["uncertain"] is True and pending[0]["next_retry_at"] is None
    _later(monkeypatch, 60)
    assert await usage.retry_pending(db) == 0
    path = f"{URL}/pending-usage/{job_id}/0/retry"
    refused = await client.post(path, headers=headers)
    assert refused.status_code == 409 and "cannot" in refused.json()["detail"]
    forced = await client.post(path, headers=headers, params={"force": True})
    assert forced.status_code == 200, forced.text
    assert forced.json()["reported"] is True
    assert len(fake.writes()) == 2

    # No connection: certainly not sent, retried in the background.
    second = job_for(printer, "b.gcode", filament_used_mm=100)
    db.add(second)
    await db.commit()
    second_id = second.id
    fake.fail = True
    await usage.record_usage(db, second_id)
    assert (await _entry(db, second_id))["uncertain"] is False
    fake.fail = False
    _later(monkeypatch, 120)
    assert await usage.retry_pending(db) == 1
    # Timed out, forced, failed without connection (recorded), retried.
    assert len(fake.writes()) == 4


async def test_retry_gives_up_after_the_last_attempt(db, settings, monkeypatch):
    del settings
    # Local spool without density: lengths cannot be booked.
    spool = LocalSpool(name="Bare", material="PLA", remaining_weight=500)
    db.add(spool)
    await db.commit()
    printer = await _printer(db, "local", spool.id)
    job = job_for(printer, "a.gcode", filament_used_mm=100)
    db.add(job)
    await db.commit()
    job_id = job.id
    await usage.record_usage(db, job_id)
    for step in range(1, usage.RETRY_MAX_ATTEMPTS + 2):
        _later(monkeypatch, step * 7 * 60)
        await usage.retry_pending(db)
    entry = await _entry(db, job_id)
    assert entry["attempts"] == usage.RETRY_MAX_ATTEMPTS
    assert entry["auto_retry"] is False
    notes = [row.note for row in (await db.exec(select(PrinterLogEntry))).all()]
    assert sum("still not booked" in note for note in notes) == 1


def test_restored_pending_usage_is_not_retried_automatically():
    raw = {
        "filament_usage": [
            {"tool": 0, "error": "down", "reported": False},
            {"tool": 1, "reported": True},
        ]
    }
    assert [
        entry.get("auto_retry") for entry in without_auto_retry(raw)["filament_usage"]
    ] == [
        False,
        None,
    ]


async def test_spool_price_prices_the_material(db, settings):
    del settings
    profile = FilamentProfile(
        name="Cheap",
        material="PLA",
        density=1.24,
        price_per_kg=40,
        filament_weight_g=1000,
    )
    db.add(profile)
    await db.commit()
    spool = LocalSpool(profile_id=profile.id, remaining_weight=1000, price=15)
    db.add(spool)
    await db.commit()
    printer = await _printer(db, "local", spool.id)
    job = job_for(printer, "a.gcode", filament_used_g=None, filament_used_mm=None)
    job.file_metadata = {"filament_used_g": 100}
    db.add(job)
    await db.commit()
    job_id = job.id
    await usage.record_usage(db, job_id)
    db.expire_all()
    stored = await db.get(PrintJob, job_id)
    assert stored.filament_usage[0]["price_per_kg"] == 15
    # 100 g at 15/kg instead of the profile's 40/kg.
    assert stored.cost["material"] == pytest.approx(1.5)


async def test_switch_moves_references(
    client, superuser_token_headers, db, fake, settings, monkeypatch
):
    del fake
    headers = superuser_token_headers
    # Local spool in use before Spoolman was configured.
    url = settings.SPOOLMAN_URL
    monkeypatch.setattr(settings, "SPOOLMAN_URL", None)
    created = await client.post(
        f"{URL}/local-spools",
        headers=headers,
        json={"name": "Galaxy Black", "material": "PLA", "color_hex": "#1a1a1a"},
    )
    spool_id = created.json()["id"]
    printer = await _printer(db, "local", spool_id)
    db.add(TagBinding(uid="04A1B2C3", provider="local", spool_id=spool_id))
    db.add(SpoolThreshold(provider="local", spool_id=spool_id, low_stock_g=250))
    await db.commit()
    printer_id = printer.id
    assert (await client.get(f"{URL}/references", headers=headers)).json() == []

    monkeypatch.setattr(settings, "SPOOLMAN_URL", url)
    status = (await client.get(f"{URL}/status", headers=headers)).json()
    assert status["foreign_references"] == 1
    refs = (await client.get(f"{URL}/references", headers=headers)).json()
    assert len(refs) == 1
    ref = refs[0]
    assert (ref["provider"], ref["spool_id"], ref["name"]) == (
        "local",
        spool_id,
        "Galaxy Black",
    )
    assert [tool["printer_name"] for tool in ref["tools"]] == ["MK4"]
    assert ref["tags"] == ["04A1B2C3"] and ref["threshold_g"] == 250
    assert ref["suggestion"] == 7  # same name in Spoolman

    bad = await client.post(
        f"{URL}/references/remap",
        headers=headers,
        json={
            "items": [
                {"provider": "local", "spool_id": spool_id, "target_spool_id": 99}
            ]
        },
    )
    assert bad.status_code == 404
    moved = await client.post(
        f"{URL}/references/remap",
        headers=headers,
        json={
            "items": [
                {"provider": "local", "spool_id": spool_id, "target_spool_id": 7}
            ],
            "archive_local": True,
        },
    )
    assert moved.status_code == 200, moved.text
    assert moved.json() == {"tools": 1, "tags": 1, "thresholds": 1, "archived": 1}
    db.expire_all()
    stored = await db.get(Printer, printer_id)
    assert (stored.spool_provider, stored.spool_id) == ("spoolman", 7)
    binding = await db.get(TagBinding, "04A1B2C3")
    assert (binding.provider, binding.spool_id) == ("spoolman", 7)
    assert (await db.get(SpoolThreshold, ("spoolman", 7))).low_stock_g == 250
    assert (await db.get(LocalSpool, spool_id)).status == "archived"
    assert (await client.get(f"{URL}/references", headers=headers)).json() == []


async def test_filaman_spool_price(fake_filaman, settings, monkeypatch):
    from app.modules.printers.inventory import filaman

    del fake_filaman
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    spool = filaman.to_spool({**FILAMAN_SPOOL, "purchase_price": 24.9})
    assert spool.price == 24.9
    assert usage.spool_price_per_kg(spool) == 24.9


async def test_filaman_status(
    client, superuser_token_headers, fake_filaman, settings, monkeypatch
):
    from app.modules.printers.inventory import filaman

    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    monkeypatch.setattr(filaman, "_status_cache", [])
    fake_filaman.routes[("GET", "/spools/statuses")] = [
        {"id": 1, "key": "new", "label": "New"},
        {"id": 4, "key": "active", "label": "Active"},
    ]
    fake_filaman.routes[("GET", "/spools/21")] = {
        **FILAMAN_SPOOL,
        "status_id": 4,
        "web_url": "https://filaman.example/spools/21",
    }
    fake_filaman.routes[("POST", "/spools/21/status")] = {"id": 5}
    headers = superuser_token_headers
    statuses = (await client.get(f"{URL}/statuses", headers=headers)).json()
    assert [item["key"] for item in statuses] == ["new", "active"]
    changed = await client.put(
        f"{URL}/spools/21/status", headers=headers, json={"status": "new"}
    )
    assert changed.status_code == 200, changed.text
    # FilaMan's own link wins; the fake still reports "active".
    assert changed.json()["url"] == "https://filaman.example/spools/21"
    assert changed.json()["status_label"] == "Active"
    assert fake_filaman.writes()[-1] == (
        "POST",
        "/spools/21/status",
        {"json": {"status": "new", "note": "Changed in modular-app"}},
    )
    unknown = await client.put(
        f"{URL}/spools/21/status", headers=headers, json={"status": "drying"}
    )
    assert unknown.status_code == 422


async def test_spoolman_has_no_status(client, superuser_token_headers, fake):
    del fake
    headers = superuser_token_headers
    assert (await client.get(f"{URL}/statuses", headers=headers)).json() == []
    refused = await client.put(
        f"{URL}/spools/7/status", headers=headers, json={"status": "new"}
    )
    assert refused.status_code == 409

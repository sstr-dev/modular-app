from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import col, select

from app.core.exceptions import DomainError
from app.modules.printers import control, wire
from app.modules.printers.history import printer_import as history_import
from app.modules.printers.models import Printer, PrinterLogEntry, PrintJob
from app.modules.printers.power import energy
from tests.modules.printers.test_operations import grant

pytestmark = pytest.mark.anyio
START = datetime(2026, 11, 1, 8, 0, tzinfo=UTC)


def entry(identity, state="completed", start=START, filename="part.gcode", **values):
    return wire.PrinterJob(
        id=identity,
        filename=filename,
        state=state,
        started_at=start.isoformat() if start else None,
        finished_at=(start + timedelta(hours=1)).isoformat() if start else None,
        print_duration=3000.0,
        filament_used_mm=2000.0,
        **values,
    )


def pages(version, *batches):
    calls = []

    async def load(_factory, printer_id, request):
        calls.append((request.skip, request.limit))
        index = len(calls) - 1
        if isinstance(batches[index], Exception):
            raise batches[index]
        return wire.PrinterHistory(
            printer_id=str(printer_id),
            printer_version=version,
            observed_at=START.isoformat(),
            skip=request.skip,
            limit=request.limit,
            has_more=index < len(batches) - 1,
            data=batches[index],
        )

    return load, calls


async def test_import_history_links_live_prints_and_skips_duplicates(
    client, normal_user_token_headers, db, monkeypatch
):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.flush()
    # Recorded live; the history reports it with a slightly different start.
    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="gcodes/part.gcode",
            state="completed",
            started_at=START + timedelta(seconds=40),
            finished_at=START + timedelta(hours=1),
            last_observed_at=START + timedelta(hours=1),
        )
    )
    await db.commit()
    printer_id = printer.id
    load, calls = pages(
        1,
        [entry("a1"), entry("a2", state="cancelled", start=START + timedelta(days=1))],
        [
            entry("a3", state="printing", start=START + timedelta(days=2)),
            entry("a4", state="interrupted", start=None),
            entry("a5", state="failed", start=START - timedelta(days=3)),
        ],
    )
    monkeypatch.setattr(control, "load_history", load)
    monkeypatch.setattr(history_import, "MAX_PAGES", 5)

    url = f"/api/v1/printer-dashboard/{printer_id}/history/import"
    assert (
        await client.post(url, headers=normal_user_token_headers)
    ).status_code == 403
    await grant(db, "printers:read", "printers:operate")
    response = await client.post(url, headers=normal_user_token_headers)
    assert response.status_code == 200
    assert response.json() == {
        "imported": 2,
        "matched": 1,
        "existing": 0,
        "skipped": 2,
        "measured": 0,
        "truncated": False,
    }
    assert calls == [(0, 50), (2, 50)]

    db.expire_all()
    jobs = (
        await db.exec(
            select(PrintJob)
            .where(PrintJob.printer_id == printer_id)
            .order_by(col(PrintJob.started_at))
        )
    ).all()
    assert [(job.source_job_id, job.state) for job in jobs] == [
        ("a5", "failed"),
        ("a1", "completed"),
        ("a2", "cancelled"),
    ]
    imported = jobs[2]
    assert imported.usage_recorded_at is not None  # never booked to spools
    assert imported.cost is not None and imported.cost["hours"] > 0
    assert imported.filament_used_mm == 2000.0
    log = (
        await db.exec(
            select(PrinterLogEntry).where(PrinterLogEntry.printer_id == printer_id)
        )
    ).one()
    assert log.note == "Imported job history: 2 new, 1 matched"

    # A second import adds nothing.
    load, _ = pages(1, [entry("a1"), entry("a2", start=START + timedelta(days=1))])
    monkeypatch.setattr(control, "load_history", load)
    again = await client.post(url, headers=normal_user_token_headers)
    assert again.json()["existing"] == 2
    assert again.json()["imported"] == 0


async def test_import_history_truncates_and_reports_agent_errors(
    client, superuser_token_headers, db, monkeypatch
):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    monkeypatch.setattr(history_import, "MAX_PAGES", 1)
    load, _ = pages(1, [entry("b1")], [entry("b2")])
    monkeypatch.setattr(control, "load_history", load)
    url = f"/api/v1/printer-dashboard/{printer.id}/history/import"
    response = await client.post(url, headers=superuser_token_headers)
    assert response.json()["truncated"] is True
    assert response.json()["imported"] == 1

    load, _ = pages(1, DomainError(status_code=409, detail="Enable moonraker.history"))
    monkeypatch.setattr(control, "load_history", load)
    failed = await client.post(url, headers=superuser_token_headers)
    assert failed.status_code == 409


async def test_recent_imports_measure_energy(db, monkeypatch):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    now = datetime.now(UTC)
    load, _ = pages(
        1,
        [
            entry("c1", start=now - timedelta(days=2)),
            entry("c2", start=now - timedelta(days=40)),
        ],
    )
    monkeypatch.setattr(control, "load_history", load)
    measured = []

    async def measure_job(_session, job, _printer):
        measured.append(job.source_job_id)
        job.energy_kwh = 0.3
        return True

    monkeypatch.setattr(energy, "measure_job", measure_job)
    engine = db.bind

    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel.ext.asyncio.session import AsyncSession

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    result = await history_import.import_history(factory, printer.id, "admin")
    assert measured == ["c1"]
    assert result.measured == 1

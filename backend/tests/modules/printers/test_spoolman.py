import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus
from app.core.exceptions import DomainError
from app.modules.printers import spoolman
from app.modules.printers.config import get_settings
from app.modules.printers.models import (
    FilamentColor,
    FilamentType,
    Printer,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio

FILAMENTS = [
    {"id": 1, "name": "Galaxy Black", "material": "PLA", "color_hex": "1a1a1a"},
    {"id": 2, "name": "Signal Red", "material": "PETG", "color_hex": "FF0000"},
    {"id": 3, "name": "No material"},
]
SPOOL = {
    "id": 7,
    "filament": {
        "name": "Galaxy Black",
        "material": "PLA",
        "color_hex": "1a1a1a",
        "vendor": {"name": "Prusament"},
        "weight": 1000,
    },
    "remaining_weight": 640.5,
    "location": "Shelf A",
}


class FakeSpoolman:
    def __init__(self):
        self.calls = []
        self.fail = False

    async def __call__(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if self.fail:
            raise spoolman.SpoolmanError("Spoolman is unreachable (ConnectError)")
        routes = {
            ("GET", "/info"): {"version": "0.22.1"},
            ("GET", "/spool"): [SPOOL, {"no": "id"}],
            ("GET", "/spool/7"): SPOOL,
            ("GET", "/filament"): FILAMENTS,
            ("PUT", "/spool/7/use"): SPOOL,
        }
        if (method, path) not in routes:
            raise DomainError(status_code=404, detail="Not found in Spoolman")
        return routes[(method, path)]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(get_settings(), "SPOOLMAN_URL", "http://spoolman:7912")
    server = FakeSpoolman()
    monkeypatch.setattr(spoolman, "request", server)
    return server


async def grant(db, *keys):
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in keys:
        permission = Permission(key=key, category="printers")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


async def test_disabled_without_url(monkeypatch):
    monkeypatch.setattr(get_settings(), "SPOOLMAN_URL", None)
    assert (await spoolman.status()).enabled is False
    with pytest.raises(DomainError, match="not configured"):
        await spoolman.request("GET", "/info")


async def test_status_spools_and_library_import(
    client, superuser_token_headers, normal_user_token_headers, db, fake
):
    await grant(db, "printers:read")
    headers = normal_user_token_headers
    status = (await client.get("/api/v1/spoolman/status", headers=headers)).json()
    assert status == {
        "enabled": True,
        "reachable": True,
        "version": "0.22.1",
        "error": None,
    }
    spools = (await client.get("/api/v1/spoolman/spools", headers=headers)).json()
    assert spools == [
        {
            "id": 7,
            "name": "Galaxy Black",
            "vendor": "Prusament",
            "material": "PLA",
            "color_hex": "#1A1A1A",
            "remaining_weight": 640.5,
            "initial_weight": 1000,
            "location": "Shelf A",
        }
    ]
    assert (
        await client.post("/api/v1/spoolman/import-filaments", headers=headers)
    ).status_code == 403
    db.add(FilamentType(name="pla"))
    await db.commit()
    first = await client.post(
        "/api/v1/spoolman/import-filaments", headers=superuser_token_headers
    )
    assert first.json() == {"types_created": 1, "colors_created": 2}
    again = await client.post(
        "/api/v1/spoolman/import-filaments", headers=superuser_token_headers
    )
    assert again.json() == {"types_created": 0, "colors_created": 0}
    colors = {c.name: c.hex_color for c in (await db.exec(select(FilamentColor))).all()}
    assert colors == {"Galaxy Black": "#1A1A1A", "Signal Red": "#FF0000"}

    fake.fail = True
    status = (await client.get("/api/v1/spoolman/status", headers=headers)).json()
    assert status["reachable"] is False and "unreachable" in status["error"]
    assert (
        await client.get("/api/v1/spoolman/spools", headers=headers)
    ).status_code == 502


async def test_assign_spool_and_report_usage_once(
    client, normal_user_token_headers, db, db_engine, fake
):
    await grant(db, "printers:read", "printers:operate")
    printer = Printer(name="K1C", provider="moonraker")
    db.add(printer)
    await db.commit()
    printer_id = printer.id
    path = f"/api/v1/printer-dashboard/{printer_id}/spool"
    assigned = await client.put(
        path, headers=normal_user_token_headers, json={"spool_id": 7}
    )
    assert assigned.status_code == 200 and assigned.json()["spoolman_spool_id"] == 7
    assert (
        await client.put(path, headers=normal_user_token_headers, json={"spool_id": 99})
    ).status_code == 404
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer_id,
        filename="part.gcode",
        state="completed",
        filament_used_mm=1234.56,
        started_at=now,
        finished_at=now,
        last_observed_at=now,
    )
    db.add(job)
    await db.commit()
    job_id = job.id

    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    bus = EventBus()
    domain_events.register_events(bus)
    reporter = spoolman.SpoolmanReporter(bus, sessions)
    event = domain_events.PrintEvent(
        printer_id=printer_id,
        printer_name="K1C",
        job_id=job_id,
        filename="part.gcode",
        state="completed",
    )
    await bus.emit("printers.print_completed", event)
    await bus.emit("printers.print_completed", event)
    uses = [call for call in fake.calls if call[0] == "PUT"]
    assert uses == [("PUT", "/spool/7/use", {"json": {"use_length": 1234.6}})]
    db.expire_all()
    stored = await db.get(PrintJob, job_id)
    assert stored.spoolman_spool_id == 7 and stored.spoolman_reported_mm == 1234.56

    # A failed report is logged and can be retried later.
    second = PrintJob(
        printer_id=printer_id,
        filename="b.gcode",
        state="failed",
        filament_used_mm=10,
        started_at=now,
        last_observed_at=now,
    )
    db.add(second)
    await db.commit()
    fake.fail = True
    async with sessions() as session:
        with pytest.raises(DomainError):
            await spoolman.report_usage(session, second.id)
    notes = [e.note for e in (await db.exec(select(PrinterLogEntry))).all()]
    assert any("not reported" in note for note in notes)
    assert any(note == "Spool: #7 Galaxy Black" for note in notes)
    reporter.close()
    assert await spoolman.report_usage(db, uuid.uuid4()) is None


async def test_http_request_errors(monkeypatch):
    import httpx2 as httpx

    monkeypatch.setattr(get_settings(), "SPOOLMAN_URL", "http://spoolman:7912")
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path.endswith("/info"):
            return httpx.Response(200, json={"version": "1"})
        if request.url.path.endswith("/missing"):
            return httpx.Response(404)
        if request.url.path.endswith("/broken"):
            return httpx.Response(200, content=b"<html>")
        return httpx.Response(500)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        spoolman.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    assert await spoolman.request("GET", "/info") == {"version": "1"}
    assert seen == ["http://spoolman:7912/api/v1/info"]
    with pytest.raises(DomainError, match="Not found"):
        await spoolman.request("GET", "/missing")
    with pytest.raises(DomainError, match="invalid JSON"):
        await spoolman.request("GET", "/broken")
    with pytest.raises(DomainError, match="HTTP 500"):
        await spoolman.request("GET", "/other")

import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus
from app.core.exceptions import DomainError
from app.modules.printers import inventory
from app.modules.printers.config import PrinterSettings, get_settings
from app.modules.printers.inventory import base, filaman, spoolman, usage
from app.modules.printers.models import (
    FilamentColor,
    FilamentType,
    Printer,
    PrinterLogEntry,
    PrintFile,
    PrintJob,
)
from app.modules.printers.settings import InventoryConfig
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio

FILAMENTS = [
    {"id": 1, "name": "Galaxy Black", "material": "PLA", "color_hex": "1a1a1a"},
    {"id": 2, "name": "Signal Red", "material": "PETG", "color_hex": "FF0000"},
    {"id": 3, "name": "No material"},
]
SPOOLS = {
    7: {
        "id": 7,
        "filament": {
            "name": "Galaxy Black",
            "material": "PLA",
            "color_hex": "1a1a1a",
            "vendor": {"name": "Prusament"},
            "weight": 1000,
            "diameter": 1.75,
            "density": 1.24,
        },
        "remaining_weight": 640.5,
        "location": "Shelf A",
    },
    8: {"id": 8, "filament": {"name": "Signal Red", "material": "PETG"}},
}
FILAMAN_FILAMENT = {
    "id": 3,
    "designation": "Prusament PLA",
    "material_type": "PLA",
    "diameter_mm": 1.75,
    "density_g_cm3": 1.24,
    "raw_material_weight_g": 1000,
    "manufacturer": {"id": 1, "name": "Prusa"},
    "colors": [
        {
            "id": 1,
            "position": 0,
            "display_name_override": None,
            "color": {"id": 4, "name": "Galaxy Black", "hex_code": "#1A1A1A"},
        }
    ],
}
FILAMAN_SPOOL = {
    "id": 21,
    "filament_id": 3,
    "location_id": 2,
    "remaining_weight_g": 800,
    "metrics": {"effective_remaining_weight_g": 790.5},
    "filament": FILAMAN_FILAMENT,
}


class FakeServer:
    def __init__(self, routes: dict, label: str):
        self.routes = routes
        self.label = label
        self.calls = []
        self.fail = False

    async def __call__(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if self.fail:
            raise base.InventoryError(f"{self.label} is unreachable (ConnectError)")
        if (method, path) not in self.routes:
            raise DomainError(status_code=404, detail=f"Not found in {self.label}")
        return self.routes[(method, path)]

    def writes(self):
        return [call for call in self.calls if call[0] in ("PUT", "POST")]


@pytest.fixture
def settings(monkeypatch):
    current = get_settings()
    for name in ("SPOOLMAN_URL", "FILAMAN_URL", "FILAMAN_API_KEY", "SPOOL_INVENTORY"):
        monkeypatch.setattr(current, name, None)
    return current


@pytest.fixture
def fake(monkeypatch, settings):
    monkeypatch.setattr(settings, "SPOOLMAN_URL", "http://spoolman:7912")
    server = FakeServer(
        {
            ("GET", "/info"): {"version": "0.22.1"},
            ("GET", "/spool"): [SPOOLS[7], {"no": "id"}],
            ("GET", "/spool/7"): SPOOLS[7],
            ("GET", "/spool/8"): SPOOLS[8],
            ("GET", "/filament"): FILAMENTS,
            ("PUT", "/spool/7/use"): SPOOLS[7],
            ("PUT", "/spool/8/use"): SPOOLS[8],
        },
        "Spoolman",
    )
    monkeypatch.setattr(spoolman, "request", server)
    return server


@pytest.fixture
def fake_filaman(monkeypatch, settings):
    monkeypatch.setattr(settings, "FILAMAN_URL", "http://filaman:8000")
    page = {"page": 1, "page_size": 200, "total": 1}
    server = FakeServer(
        {
            ("GET", "/spools"): {**page, "items": [FILAMAN_SPOOL]},
            ("GET", "/spools/21"): FILAMAN_SPOOL,
            ("GET", "/locations"): {**page, "items": [{"id": 2, "name": "Dry box"}]},
            ("GET", "/filaments"): {**page, "items": [FILAMAN_FILAMENT]},
            ("POST", "/spools/21/consumptions"): {"id": 1},
        },
        "FilaMan",
    )
    monkeypatch.setattr(filaman, "request", server)
    return server


async def grant(db, *keys):
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in keys:
        permission = Permission(key=key, category="printers")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


def recorder(db_engine):
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    bus = EventBus()
    domain_events.register_events(bus)
    return bus, sessions, usage.UsageRecorder(bus, sessions)


def completed(job: PrintJob, printer: Printer) -> domain_events.PrintEvent:
    return domain_events.PrintEvent(
        printer_id=printer.id,
        printer_name=printer.name,
        job_id=job.id,
        filename=job.filename,
        state=job.state,
    )


def job_for(printer: Printer, filename: str, **values) -> PrintJob:
    now = get_datetime_utc()
    values.setdefault("state", "completed")
    return PrintJob(
        printer_id=printer.id,
        filename=filename,
        started_at=now,
        finished_at=now,
        last_observed_at=now,
        **values,
    )


@pytest.mark.usefixtures("settings")
async def test_disabled_without_configuration():
    assert (await inventory.status()).enabled is False
    with pytest.raises(DomainError, match="No spool inventory"):
        await inventory.client()


def test_inventory_selection():
    def config(**values):
        return InventoryConfig(**values)

    assert config(spoolman_url="http://s").active == "spoolman"
    only_filaman = config(filaman_url="http://f", filaman_api_key="k")
    assert only_filaman.active == "filaman"
    # FilaMan needs its API key; both without a choice is ambiguous.
    assert config(filaman_url="http://f").active is None
    assert (
        config(
            spoolman_url="http://s", filaman_url="http://f", filaman_api_key="k"
        ).active
        is None
    )
    both = config(
        spoolman_url="http://s",
        filaman_url="http://f",
        filaman_api_key="k",
        provider="filaman",
    )
    assert both.active == "filaman"
    with pytest.raises(ValueError, match="SPOOL_INVENTORY"):
        PrinterSettings(
            _env_file=None,
            SPOOLMAN_URL="http://s",
            FILAMAN_URL="http://f",
            FILAMAN_API_KEY="k",
        )


async def test_status_spools_and_library_import(
    client, superuser_token_headers, normal_user_token_headers, db, fake
):
    await grant(db, "printers:read")
    headers = normal_user_token_headers
    url = "/api/v1/spool-inventory"
    status = (await client.get(f"{url}/status", headers=headers)).json()
    assert status == {
        "provider": "spoolman",
        "label": "Spoolman",
        "enabled": True,
        "reachable": True,
        "version": "0.22.1",
        "error": None,
    }
    spools = (await client.get(f"{url}/spools", headers=headers)).json()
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
            "diameter_mm": 1.75,
            "density": 1.24,
            "low_stock": False,
            "threshold_g": 100.0,
            "low_stock_g": None,
        }
    ]
    # Own threshold needs printers:operate.
    own = f"{url}/spools/7/low-stock"
    assert (
        await client.put(own, headers=headers, json={"low_stock_g": 700})
    ).status_code == 403
    assert (
        await client.put(
            own, headers=superuser_token_headers, json={"low_stock_g": 700}
        )
    ).status_code == 204
    spool = (await client.get(f"{url}/spools", headers=headers)).json()[0]
    assert (spool["low_stock"], spool["threshold_g"], spool["low_stock_g"]) == (
        True,
        700,
        700,
    )
    await client.put(own, headers=superuser_token_headers, json={"low_stock_g": None})
    assert (await client.get(f"{url}/spools", headers=headers)).json()[0][
        "low_stock_g"
    ] is None
    assert (
        await client.post(f"{url}/import-filaments", headers=headers)
    ).status_code == 403
    db.add(FilamentType(name="pla"))
    await db.commit()
    first = await client.post(
        f"{url}/import-filaments", headers=superuser_token_headers
    )
    assert first.json() == {"types_created": 1, "colors_created": 2}
    again = await client.post(
        f"{url}/import-filaments", headers=superuser_token_headers
    )
    assert again.json() == {"types_created": 0, "colors_created": 0}
    colors = {c.name: c.hex_color for c in (await db.exec(select(FilamentColor))).all()}
    assert colors == {"Galaxy Black": "#1A1A1A", "Signal Red": "#FF0000"}

    fake.fail = True
    status = (await client.get(f"{url}/status", headers=headers)).json()
    assert status["reachable"] is False and "unreachable" in status["error"]
    assert (await client.get(f"{url}/spools", headers=headers)).status_code == 502


async def test_single_tool_usage_is_booked_once(
    client, normal_user_token_headers, db, db_engine, fake
):
    await grant(db, "printers:read", "printers:operate")
    printer = Printer(name="K1C", provider="moonraker")
    db.add(printer)
    await db.commit()
    path = f"/api/v1/printer-dashboard/{printer.id}/spool"
    assigned = await client.put(
        path, headers=normal_user_token_headers, json={"spool_id": 7}
    )
    body = assigned.json()
    assert assigned.status_code == 200
    assert (body["spool_provider"], body["spool_id"]) == ("spoolman", 7)
    assert body["tools"] == [
        {
            "index": 0,
            "material": None,
            "color": None,
            "spool_provider": "spoolman",
            "spool_id": 7,
        }
    ]
    assert (
        await client.put(path, headers=normal_user_token_headers, json={"spool_id": 99})
    ).status_code == 404
    assert (
        await client.put(
            path, headers=normal_user_token_headers, json={"spool_id": 7, "tool": 1}
        )
    ).status_code == 422
    job = job_for(printer, "part.gcode", filament_used_mm=1234.56)
    db.add(job)
    await db.commit()

    bus, sessions, recording = recorder(db_engine)
    await bus.emit("printers.print_completed", completed(job, printer))
    await bus.emit("printers.print_completed", completed(job, printer))
    assert fake.writes() == [("PUT", "/spool/7/use", {"json": {"use_length": 1234.6}})]
    job_id = job.id
    db.expire_all()
    await db.refresh(printer)
    stored = await db.get(PrintJob, job_id)
    assert stored.usage_recorded_at is not None
    assert stored.filament_usage == [
        {
            "tool": 0,
            "material": None,
            "color": None,
            "used_mm": 1234.6,
            "used_g": None,
            "spool_provider": "spoolman",
            "spool_id": 7,
            "reported": True,
            "error": None,
        }
    ]

    # A failed booking keeps the error and is logged; it is not retried.
    second = job_for(printer, "b.gcode", state="failed", filament_used_mm=10)
    db.add(second)
    await db.commit()
    fake.fail = True
    async with sessions() as session:
        result = await usage.record_usage(session, second.id)
    assert result[0].reported is False and "unreachable" in result[0].error
    async with sessions() as session:
        assert await usage.record_usage(session, second.id) is None
    notes = [e.note for e in (await db.exec(select(PrinterLogEntry))).all()]
    assert any("not booked" in note for note in notes)
    assert "Spool: Spoolman #7 Galaxy Black" in notes
    recording.close()
    assert await usage.record_usage(db, uuid.uuid4()) is None


async def test_multi_tool_usage_from_print_file(
    client, normal_user_token_headers, db, db_engine, fake
):
    """An 8-tool INDX print books each tool's share to that tool's spool."""
    await grant(db, "printers:read", "printers:operate")
    db.add(FilamentType(name="PETG"))
    printer = Printer(name="Core One INDX", provider="prusalink", tool_count=8)
    db.add(printer)
    await db.commit()
    base_path = f"/api/v1/printer-dashboard/{printer.id}"
    for tool, spool in ((0, 7), (2, 8)):
        response = await client.put(
            f"{base_path}/spool",
            headers=normal_user_token_headers,
            json={"spool_id": spool, "tool": tool},
        )
        assert response.status_code == 200
    material = await client.put(
        f"{base_path}/material",
        headers=normal_user_token_headers,
        json={"tool": 2, "material": "PETG"},
    )
    tools = material.json()["tools"]
    assert len(tools) == 8 and tools[2]["material"] == "PETG"
    assert tools[2]["spool_id"] == 8 and tools[1]["spool_id"] is None

    db.add(
        PrintFile(
            filename="multi.bgcode",
            size=1,
            sha256="0" * 64,
            filament_used_mm=400,
            tool_count=8,
            tools=[
                {"index": 0, "filament_type": "PLA", "used_mm": 100, "used_g": 0.3},
                {"index": 1, "filament_type": "PLA", "used_mm": 0, "used_g": 0},
                {"index": 2, "filament_type": "PETG", "used_mm": 300, "used_g": 0.9},
            ],
        )
    )
    # PrusaLink reports no measured length: a cancelled print counts by progress.
    job = job_for(printer, "/usb/multi.bgcode", state="cancelled", progress=0.5)
    db.add(job)
    await db.commit()
    bus, _sessions, recording = recorder(db_engine)
    await bus.emit("printers.print_cancelled", completed(job, printer))
    recording.close()
    assert fake.writes() == [
        ("PUT", "/spool/7/use", {"json": {"use_length": 50.0}}),
        ("PUT", "/spool/8/use", {"json": {"use_length": 150.0}}),
    ]
    job_id = job.id
    db.expire_all()
    await db.refresh(printer)
    stored = await db.get(PrintJob, job_id)
    assert [(e["tool"], e["material"], e["used_g"]) for e in stored.filament_usage] == [
        (0, "PLA", 0.15),
        (2, "PETG", 0.45),
    ]

    # Without a print file the split is unknown on multi-tool printers.
    unknown = job_for(printer, "other.gcode", filament_used_mm=50)
    db.add(unknown)
    await db.commit()
    async with _sessions() as session:
        assert await usage.record_usage(session, unknown.id) == []
    notes = [e.note for e in (await db.exec(select(PrinterLogEntry))).all()]
    assert any("per-tool usage unknown" in note for note in notes)
    assert "T2 Spool: Spoolman #8 Signal Red" in notes

    # Reducing the tool count drops assignments of removed tools.
    printer_row = await db.get(Printer, printer.id)
    printer_row.tool_count = 2
    printer_row.trim_tools()
    assert printer_row.tool_slots == {}


def test_plan_usage_scales_to_measured_length():
    printer = Printer(name="XL", provider="prusalink", tool_count=2)
    printer.set_tool(1, spool_provider="filaman", spool_id=21, material="PETG")
    file = PrintFile(
        filename="x.gcode",
        size=1,
        sha256="",
        tools=[
            {"index": 0, "used_mm": 100, "used_g": 1},
            {"index": 1, "used_mm": 300, "used_g": 3},
        ],
    )
    job = PrintJob(
        printer_id=uuid.uuid4(),
        filename="x.gcode",
        state="failed",
        filament_used_mm=200,
        started_at=get_datetime_utc(),
        last_observed_at=get_datetime_utc(),
    )
    planned = usage.plan_usage(job, printer, file)
    assert [(e.tool, e.used_mm, e.used_g, e.spool_id) for e in planned] == [
        (0, 50.0, 0.5, None),
        (1, 150.0, 1.5, 21),
    ]
    assert planned[1].material == "PETG"
    job.filament_used_mm = None
    job.progress = None
    assert usage.plan_usage(job, printer, file) == []
    assert usage.plan_usage(job, printer, None) == []


async def test_filaman_spools_import_and_consumption(
    client, superuser_token_headers, db, db_engine, fake_filaman, settings, monkeypatch
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    headers = superuser_token_headers
    url = "/api/v1/spool-inventory"
    status = (await client.get(f"{url}/status", headers=headers)).json()
    assert (status["provider"], status["label"], status["reachable"]) == (
        "filaman",
        "FilaMan",
        True,
    )
    spools = (await client.get(f"{url}/spools", headers=headers)).json()
    assert spools == [
        {
            "id": 21,
            "name": "Prusament PLA Galaxy Black",
            "vendor": "Prusa",
            "material": "PLA",
            "color_hex": "#1A1A1A",
            "remaining_weight": 790.5,
            "initial_weight": 1000,
            "location": "Dry box",
            "diameter_mm": 1.75,
            "density": 1.24,
            "low_stock": False,
            "threshold_g": 100.0,
            "low_stock_g": None,
        }
    ]
    imported = await client.post(f"{url}/import-filaments", headers=headers)
    assert imported.json() == {"types_created": 1, "colors_created": 1}

    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    assigned = await client.put(
        f"/api/v1/printer-dashboard/{printer.id}/spool",
        headers=headers,
        json={"spool_id": 21},
    )
    assert assigned.json()["spool_provider"] == "filaman"
    # Grams from the slicer are booked directly.
    db.add(
        PrintFile(
            filename="g.gcode", size=1, sha256="", filament_used_g=12.5, tool_count=1
        )
    )
    first = job_for(printer, "g.gcode")
    # Only a measured length: converted with diameter and density.
    second = job_for(printer, "m.gcode", filament_used_mm=1000)
    db.add_all([first, second])
    await db.commit()
    _bus, sessions, recording = recorder(db_engine)
    recording.close()
    async with sessions() as session:
        await usage.record_usage(session, first.id)
        await usage.record_usage(session, second.id)
    consumptions = [call[2]["json"] for call in fake_filaman.writes()]
    assert consumptions == [
        {"delta_weight_g": 12.5, "note": "g.gcode (T0) on MK4"},
        {"delta_weight_g": 2.98, "note": "m.gcode (T0) on MK4"},
    ]

    # Without density the weight is unknown and nothing is booked.
    fake_filaman.routes[("GET", "/spools/21")] = {
        **FILAMAN_SPOOL,
        "filament": {**FILAMAN_FILAMENT, "density_g_cm3": None},
    }
    third = job_for(printer, "n.gcode", filament_used_mm=1000)
    db.add(third)
    await db.commit()
    async with sessions() as session:
        result = await usage.record_usage(session, third.id)
    assert result[0].reported is False and "density" in result[0].error
    assert len(fake_filaman.writes()) == 2


def test_grams_conversion():
    assert round(base.grams(1000, 1.75, 1.24), 3) == 2.983
    assert base.grams(1000, None, 1.24) is None


async def test_http_request_errors(monkeypatch, settings):
    import httpx2 as httpx

    monkeypatch.setattr(settings, "SPOOLMAN_URL", "http://spoolman:7912")
    monkeypatch.setattr(settings, "FILAMAN_URL", "http://filaman:8000")
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.url.path.endswith("/info"):
            return httpx.Response(200, json={"version": "1"})
        if request.url.path.endswith("/missing"):
            return httpx.Response(404)
        if request.url.path.endswith("/broken"):
            return httpx.Response(200, content=b"<html>")
        if request.url.path.endswith("/denied"):
            return httpx.Response(401)
        return httpx.Response(500)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        base.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    assert await spoolman.request("GET", "/info") == {"version": "1"}
    await filaman.request("GET", "/info")
    assert seen == [
        ("http://spoolman:7912/api/v1/info", None),
        ("http://filaman:8000/api/v1/info", "ApiKey secret"),
    ]
    with pytest.raises(DomainError, match="Not found in Spoolman"):
        await spoolman.request("GET", "/missing")
    with pytest.raises(DomainError, match="invalid JSON"):
        await spoolman.request("GET", "/broken")
    with pytest.raises(DomainError, match="rejected the credentials"):
        await filaman.request("GET", "/denied")
    with pytest.raises(DomainError, match="HTTP 500"):
        await spoolman.request("GET", "/other")

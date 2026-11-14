import logging
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from agent.modules.moonraker import MoonrakerModule
from agent.modules.octoprint import OctoPrintModule
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.printers import control
from app.modules.printers.models import Printer, PrinterLogEntry, PrintJob
from app.modules.printers.power import live as plug_live
from tests.modules.printers.test_http_drivers import FakeHttp, build

pytestmark = pytest.mark.anyio


def moonraker():
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("motion-test")),
        {
            "printer_id": str(uuid.uuid4()),
            "printer_version": 1,
            "provider_parms": {"url": "http://printer"},
        },
    )
    module._call = AsyncMock(return_value="ok")
    return module


async def test_moonraker_motion_gcode():
    module = moonraker()
    await module.execute("moonraker.home", {})
    await module.execute("moonraker.temperature", {"heater": "nozzle", "target": 215})
    await module.execute(
        "moonraker.temperature", {"heater": "nozzle", "tool": 1, "target": 0}
    )
    await module.execute("moonraker.temperature", {"heater": "bed", "target": 60.5})
    result = await module.execute("moonraker.speed", {"percent": 120})
    assert result["accepted"] is True
    scripts = [call.args[1]["script"] for call in module._call.await_args_list]
    assert scripts == [
        "G28",
        "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=215",
        "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=0",
        "SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET=60.5",
        "M220 S120",
    ]
    with pytest.raises(ValidationError):
        await module.execute("moonraker.temperature", {"heater": "bed", "target": 200})
    with pytest.raises(ValidationError):
        await module.execute("moonraker.speed", {"percent": 5})
    with pytest.raises(ValueError, match="no parameters"):
        await module.execute("moonraker.home", {"axes": "x"})


async def test_octoprint_motion_rest():
    module = build(OctoPrintModule, api_key="secret")
    http = FakeHttp(
        {
            ("POST", "/api/printer/printhead"): (204, None),
            ("POST", "/api/printer/tool"): (204, None),
            ("POST", "/api/printer/bed"): (204, None),
        }
    )
    module.request = http
    await module.execute("octoprint.home", {})
    await module.execute(
        "octoprint.temperature", {"heater": "nozzle", "tool": 1, "target": 200}
    )
    await module.execute("octoprint.temperature", {"heater": "bed", "target": 55})
    await module.execute("octoprint.speed", {"percent": 150})
    assert [(path, kwargs["json"]) for _, path, kwargs in http.calls] == [
        ("/api/printer/printhead", {"command": "home", "axes": ["x", "y", "z"]}),
        ("/api/printer/tool", {"command": "target", "targets": {"tool1": 200.0}}),
        ("/api/printer/bed", {"command": "target", "target": 55.0}),
        ("/api/printer/printhead", {"command": "feedrate", "factor": 150}),
    ]
    with pytest.raises(ValueError, match="50-200"):
        await module.execute("octoprint.speed", {"percent": 250})


async def test_motion_endpoints(
    client, superuser_token_headers, db, db_engine, monkeypatch
):
    printer = Printer(name="Alpha", provider="moonraker")
    plain = Printer(name="MK4", provider="prusalink")
    db.add_all([printer, plain])
    await db.commit()
    printer_id, plain_id = printer.id, plain.id
    calls = []

    async def run_command(_factory, _printer_id, topic, payload, _purpose, *_, **__):
        calls.append((topic, payload))
        return {"accepted": True}, ()

    async def no_views(_session, _printer_id=None):
        return []

    monkeypatch.setattr(control, "run_command", run_command)
    monkeypatch.setattr(plug_live, "_live_views", no_views)
    base = f"/api/v1/printer-dashboard/{printer_id}"
    headers = superuser_token_headers
    assert (await client.post(f"{base}/home", headers=headers)).status_code == 200
    response = await client.post(
        f"{base}/temperature",
        headers=headers,
        json={"heater": "nozzle", "tool": 0, "target": 210},
    )
    assert response.json() == {"message": "Nozzle T0 target set"}
    assert (
        await client.post(f"{base}/speed", headers=headers, json={"percent": 80})
    ).status_code == 200
    assert (
        await client.post(
            f"{base}/temperature",
            headers=headers,
            json={"heater": "bed", "target": 999},
        )
    ).status_code == 422
    assert calls == [
        ("home", {}),
        ("temperature", {"heater": "nozzle", "tool": 0, "target": 210.0}),
        ("speed", {"percent": 80}),
    ]
    notes = (await db.exec(select(PrinterLogEntry.note))).all()
    assert sorted(notes) == ["Home axes", "Nozzle T0 target 210 °C", "Speed 80 %"]

    # Homing is refused while a print is open.
    now = get_datetime_utc()
    db.add(
        PrintJob(
            printer_id=printer_id,
            filename="part.gcode",
            state="printing",
            started_at=now - timedelta(minutes=5),
            last_observed_at=now,
        )
    )
    await db.commit()
    refused = await client.post(f"{base}/home", headers=headers)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Homing is not possible while printing"

    # PrusaLink has no motion commands.
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    monkeypatch.undo()
    with pytest.raises(DomainError, match="does not support"):
        async with sessions() as session:
            await control.command_target(session, plain_id, "speed", "printer control")

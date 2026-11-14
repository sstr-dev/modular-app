import asyncio
import logging
import uuid
from types import SimpleNamespace

import httpx2 as httpx
import pytest

from agent.modules import builtin_modules
from agent.modules.octoprint import OctoPrintModule
from agent.modules.prusalink import PrusaLinkModule
from app.modules.printers.wire import PrinterMessage

pytestmark = pytest.mark.anyio


def build(module_class, **parms):
    definition = builtin_modules()[module_class.plugin]
    context = SimpleNamespace(
        logger=logging.getLogger("driver-test"), instance=None, transfers=None
    )
    options = definition.config_model.model_validate(
        {
            "printer_id": str(uuid.uuid4()),
            "printer_version": 1,
            "provider_parms": {"url": "http://printer", **parms},
        }
    ).model_dump()
    return module_class(context, options)


class FakeHttp:
    """Routes (method, path) to JSON responses and records requests."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    async def __call__(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        status, body = self.routes.get((method, path), (404, None))
        return httpx.Response(
            status,
            json=body,
            request=httpx.Request(method, "http://printer" + path),
        )


def test_actions_are_advertised():
    modules = builtin_modules()
    base = ("info", "pause", "resume", "cancel", "print_file")
    assert {f"prusalink.{name}" for name in base} == modules["prusalink"].actions
    assert {
        f"octoprint.{name}" for name in (*base, "home", "temperature", "speed")
    } == modules["octoprint"].actions
    assert {"moonraker.home", "moonraker.temperature", "moonraker.speed"} <= modules[
        "moonraker"
    ].actions


async def test_octoprint_state_mapping_and_commands():
    module = build(OctoPrintModule, api_key="secret")
    assert module.headers() == {"X-Api-Key": "secret"}
    printing = {
        ("GET", "/api/printer"): (
            200,
            {
                "state": {
                    "text": "Printing",
                    "flags": {"printing": True, "operational": True},
                },
                "temperature": {
                    "tool0": {"actual": 214.8, "target": 215},
                    "bed": {"actual": 60.1, "target": 60},
                },
            },
        ),
        ("GET", "/api/job"): (
            200,
            {
                "job": {
                    "file": {"name": "part.gcode"},
                    "estimatedPrintTime": 3600,
                    "filament": {"tool0": {"length": 1234.5}},
                },
                "progress": {
                    "completion": 42.0,
                    "printTime": 1500,
                    "printTimeLeft": 2100,
                },
            },
        ),
    }
    module.request = FakeHttp(printing)
    state = PrinterMessage.validate_python(await module.read_state())
    assert state.state == "printing" and state.filename == "part.gcode"
    assert state.progress == 0.42 and state.estimated_duration == 3600
    assert {t.name for t in state.temperatures} == {"nozzle", "bed"}

    done = dict(printing)
    done[("GET", "/api/printer")] = (
        200,
        {"state": {"flags": {"operational": True, "ready": True}}, "temperature": {}},
    )
    done[("GET", "/api/job")] = (
        200,
        {"job": {"file": {"name": "part.gcode"}}, "progress": {"completion": 100.0}},
    )
    module.request = FakeHttp(done)
    assert (await module.read_state())["state"] == "completed"
    done[("GET", "/api/job")] = (200, {"job": {"file": {"name": None}}, "progress": {}})
    assert (await module.read_state())["state"] == "idle"
    module.request = FakeHttp(
        {("GET", "/api/printer"): (409, None), ("GET", "/api/job"): (200, {})}
    )
    assert (await module.read_state())["state"] == "unknown"

    http = FakeHttp(
        {
            ("POST", "/api/job"): (204, None),
            ("POST", "/api/files/local"): (
                201,
                {"files": {"local": {"name": "a.gcode"}}},
            ),
        }
    )
    module.request = http
    await module.execute("octoprint.pause", {})
    await module.execute("octoprint.cancel", {})
    assert [call[2]["json"] for call in http.calls] == [
        {"command": "pause", "action": "pause"},
        {"command": "cancel"},
    ]
    result = await module.upload("a.gcode", b"G28", True)
    assert result == {"filename": "a.gcode", "started": True}
    assert http.calls[-1][2]["data"] == {"select": "true", "print": "true"}
    with pytest.raises(ValueError):
        await module.execute("octoprint.history", {})


async def test_prusalink_state_mapping_and_commands():
    module = build(PrusaLinkModule, username="maker", password="pw", storage="usb")
    assert isinstance(module.auth(), httpx.DigestAuth)
    routes = {
        ("GET", "/api/v1/status"): (
            200,
            {
                "printer": {
                    "state": "PRINTING",
                    "temp_nozzle": 220,
                    "target_nozzle": 220,
                    "temp_bed": 60,
                    "target_bed": 60,
                }
            },
        ),
        ("GET", "/api/v1/job"): (
            200,
            {
                "id": 12,
                "progress": 50,
                "time_printing": 600,
                "time_remaining": 600,
                "file": {"display_name": "Clip.gcode"},
            },
        ),
        ("PUT", "/api/v1/job/12/resume"): (204, None),
        ("DELETE", "/api/v1/job/12"): (204, None),
        ("PUT", "/api/v1/files/usb/My%20Clip.gcode"): (201, None),
    }
    http = FakeHttp(routes)
    module.request = http
    state = PrinterMessage.validate_python(await module.read_state())
    assert state.state == "printing" and state.progress == 0.5
    assert state.estimated_duration == 1200 and state.filename == "Clip.gcode"
    for raw, expected in (
        ("FINISHED", "completed"),
        ("STOPPED", "cancelled"),
        ("ATTENTION", "paused"),
        ("IDLE", "idle"),
    ):
        routes[("GET", "/api/v1/status")] = (200, {"printer": {"state": raw}})
        assert (await module.read_state())["state"] == expected
    await module.execute("prusalink.resume", {})
    await module.execute("prusalink.cancel", {})
    assert ("PUT", "/api/v1/job/12/resume") in [(m, p) for m, p, _ in http.calls]
    assert ("DELETE", "/api/v1/job/12") in [(m, p) for m, p, _ in http.calls]
    await module.upload("My Clip.gcode", b"G28", False)
    method, path, kwargs = http.calls[-1]
    assert (method, path) == ("PUT", "/api/v1/files/usb/My%20Clip.gcode")
    assert kwargs["headers"]["Print-After-Upload"] == "?0"


async def test_poll_loop_reports_connection_status_and_identity(monkeypatch):
    module = build(PrusaLinkModule, api_key="k")
    routes = {
        ("GET", "/api/v1/status"): (200, {"printer": {"state": "IDLE"}}),
        ("GET", "/api/v1/job"): (204, None),
        ("GET", "/api/version"): (
            200,
            {"hostname": "mk4", "firmware": "6.1.3", "printer_type": "MK4S"},
        ),
        ("GET", "/api/v1/info"): (200, {}),
    }
    module.request = FakeHttp(routes)
    emitted = []

    async def emit(_kind, topic, payload):
        emitted.append((topic, payload))

    calls = 0

    async def sleep(_seconds):
        nonlocal calls
        calls += 1
        if calls == 1:
            routes.pop(("GET", "/api/v1/status"))
            return
        raise asyncio.CancelledError

    monkeypatch.setattr("agent.modules.http_printer.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await module.run(emit)
    topics = [topic for topic, _ in emitted]
    assert topics == [
        "prusalink.connection",
        "prusalink.status",
        "prusalink.info",
        "prusalink.connection",
    ]
    assert emitted[0][1]["connection"] == "online"
    assert emitted[2][1]["model"] == "MK4S"
    assert emitted[3][1]["connection"] == "offline"
    for _topic, payload in emitted:
        PrinterMessage.validate_python(payload)

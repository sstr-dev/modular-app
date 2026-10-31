import asyncio
import logging
import uuid
from types import SimpleNamespace

import httpx2 as httpx
import pytest
from pydantic import ValidationError

from agent.modules import builtin_modules
from agent.modules.moonraker import MoonrakerConfig, MoonrakerModule

pytestmark = pytest.mark.anyio


def options(name="first"):
    return {
        "printer_id": str(uuid.uuid4()),
        "printer_version": 2,
        "provider_variant": "default",
        "provider_parms": {
            "url": f"http://{name}:7125/prefix",
            "api_key": name + "-secret",
        },
    }


async def test_instances_use_separate_settings_and_no_secret_in_reports(monkeypatch):
    actual_client = httpx.AsyncClient
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "result": {
                    "hostname": request.url.host,
                    "software_version": "v0.12",
                    "state": "ready",
                    "extra": {
                        "cpu": "test-cpu",
                        "api_key": request.headers["X-Api-Key"],
                    },
                }
            },
        )

    def client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
        return actual_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr("agent.modules.moonraker.httpx.AsyncClient", client)
    context = SimpleNamespace(logger=logging.getLogger("test"))
    modules = [
        builtin_modules()["moonraker"].build(
            SimpleNamespace(
                logger=context.logger, instance=SimpleNamespace(config=options(name))
            )
        )
        for name in ("first", "second")
    ]
    reports = await asyncio.gather(*(module.info() for module in modules))
    assert [report["name"] for report in reports] == ["first", "second"]
    assert len({report["printer_id"] for report in reports}) == 2
    for request in requests:
        assert request.url.path == "/prefix/printer/info"
        assert request.headers["X-Api-Key"] == request.url.host + "-secret"
    assert all(
        report["schema_version"] == 1 and report["kind"] == "identity"
        for report in reports
    )
    assert "secret" not in str(reports)
    assert all(report["source_body"]["state"] == "ready" for report in reports)
    assert all(
        report["source_body"]["extra"] == {"cpu": "test-cpu", "api_key": "[redacted]"}
        for report in reports
    )
    assert all(report["printer_version"] == 2 for report in reports)
    assert "moonraker" in builtin_modules()
    with pytest.raises(ValueError):
        await modules[0].execute("moonraker.start", {})


async def test_retry_and_cancellation_do_not_escape_module(monkeypatch):
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")), options()
    )
    module.config.provider_parms.websocket.enabled = False
    calls = 0
    sleeps = []
    emitted = []

    async def info():
        nonlocal calls
        calls += 1
        if calls < 3:
            raise httpx.ConnectError("unavailable")
        return {"printer_id": str(module.config.printer_id)}

    async def sleep(delay):
        sleeps.append(delay)
        if delay == 60:
            raise asyncio.CancelledError()

    async def emit(*args):
        emitted.append(args)

    monkeypatch.setattr(module, "info", info)
    monkeypatch.setattr("agent.modules.moonraker.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await module.run(emit)
    assert sleeps == [1, 2, 60]
    assert emitted == [
        ("event", "moonraker.info", {"printer_id": str(module.config.printer_id)})
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"printer_version": 0},
        {"provider_variant": "unknown"},
        {"provider_variant": "klipper"},
        {"provider_parms": {"url": "file:///etc/passwd"}},
        {"provider_parms": {"url": "http://user:password@host"}},
        {"provider_parms": {"url": "http://host", "api_key": "bad\r\nkey"}},
    ],
)
async def test_invalid_configuration_is_rejected(change):
    with pytest.raises(ValidationError):
        MoonrakerConfig.model_validate({**options(), **change})


@pytest.mark.parametrize(
    "variant", [None, "default", "creality", "creality_nexusp"]
)
async def test_moonraker_variants_retain_their_configuration(variant):
    config = MoonrakerConfig.model_validate({**options(), "provider_variant": variant})
    assert config.provider_variant == variant
    assert config.provider_parms.url.host == "first"


async def test_websocket_info_preserves_provider_body():
    from unittest.mock import AsyncMock

    from app.modules.printers.wire import PrinterMessage

    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")), options()
    )
    module.websocket.socket = object()
    source = {
        "hostname": "printer",
        "software_version": "v1",
        "state_message": "Ready",
        "cpu_info": "ARM",
        "extra": [1, True, None],
    }
    module.websocket.request = AsyncMock(return_value=source)
    report = await module.info()
    assert report["source_body"] == source
    assert PrinterMessage.validate_python(report).source_body == source
    assert report["name"] == "printer"
    module.websocket.request.assert_awaited_once_with("printer.info")

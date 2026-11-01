import asyncio
import json
import logging
from contextlib import suppress

import pytest
from pydantic import ValidationError
from websockets.asyncio.server import serve

from agent.logging import AgentFormatter
from agent.modules.moonraker_socket import (
    DirectConnect,
    MoonrakerSocket,
    RpcError,
    WebSocketConfig,
    websocket_url,
)

pytestmark = pytest.mark.anyio


def socket_client(url, **settings):
    return MoonrakerSocket(
        WebSocketConfig.model_validate(settings),
        base_url=url,
        api_key="top-secret",
        printer_id="printer-one",
        printer_version=3,
        variant="creality",
        logger=logging.LoggerAdapter(
            logging.getLogger("test.moonraker"), {"instance_id": "instance-one"}
        ),
    )


async def stop(task):
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def test_real_socket_subscriptions_filters_logging_and_correlation(caplog):
    captured = []
    online = asyncio.Event()
    notification_seen = asyncio.Event()
    subscriptions = []
    reverse = []
    requests = []

    async def server(socket):
        assert socket.request.path == "/prefix/websocket"
        assert socket.request.headers["X-Api-Key"] == "top-secret"
        async for raw in socket:
            message = json.loads(raw)
            requests.append(message)
            method = message["method"]
            if method == "printer.objects.list":
                result = {"objects": ["extruder", "box"]}
            elif method == "printer.objects.subscribe":
                subscriptions.append(message["params"]["objects"])
                result = {
                    "status": {
                        "extruder": {"temperature": 200, "target": 210},
                        "box": {"slots": []},
                    },
                    "eventtime": 1,
                }
            elif method in {"printer.info", "server.info"}:
                reverse.append(message)
                if len(reverse) == 2:
                    for reply in reversed(reverse):
                        await socket.send(
                            json.dumps(
                                {
                                    "jsonrpc": "2.0",
                                    "id": reply["id"],
                                    "result": {"method": reply["method"]},
                                }
                            )
                        )
                continue
            elif method == "error":
                await socket.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": message["id"],
                            "error": {"message": "top-secret"},
                        }
                    )
                )
                continue
            else:
                continue
            await socket.send(
                json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result})
            )
            if method == "printer.objects.subscribe":
                for event, params in [
                    ("notify_status_update", [{"extruder": {"temperature": 205}}, 2]),
                    (
                        "notify_gcode_response",
                        [{"api_key": "top-secret", "text": "contains top-secret"}],
                    ),
                    ("notify_filelist_changed", [{"action": "create_file"}]),
                ]:
                    await socket.send(
                        json.dumps(
                            {"jsonrpc": "2.0", "method": event, "params": params}
                        )
                    )

    async def emit(kind, topic, payload):
        captured.append((kind, topic, payload))
        if topic == "moonraker.connection" and payload["state"] == "online":
            online.set()
        if topic == "moonraker.notification":
            notification_seen.set()

    caplog.set_level(logging.INFO, logger="test.moonraker")
    async with serve(server, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        client = socket_client(
            f"http://127.0.0.1:{port}/prefix",
            status_interval=0.5,
            capture_events=["notify_status_update", "notify_filelist_changed"],
            logging={
                "send": True,
                "receive": True,
                "events": ["printer.objects.subscribe", "notify_gcode_response"],
                "payload": True,
            },
        )
        task = asyncio.create_task(client.run(emit))
        try:
            await asyncio.wait_for(online.wait(), 3)
            results = await asyncio.wait_for(
                asyncio.gather(
                    client.request("printer.info"), client.request("server.info")
                ),
                3,
            )
            assert results == [{"method": "printer.info"}, {"method": "server.info"}]
            with pytest.raises(RpcError, match="Moonraker RPC failed"):
                await client.request("error")
            await asyncio.wait_for(notification_seen.wait(), 3)
            async with asyncio.timeout(3):
                while not any(
                    topic == "moonraker.status"
                    and payload["status"].get("extruder", {}).get("temperature") == 205
                    for _, topic, payload in captured
                ):
                    await asyncio.sleep(0.01)
            assert subscriptions == [{"extruder": None, "box": None}]
            statuses = [
                payload for _, topic, payload in captured if topic == "moonraker.status"
            ]
            assert statuses[-1]["status"]["extruder"] == {
                "temperature": 205,
                "target": 210,
            }
            assert all(
                payload["printer_id"] == "printer-one" for _, _, payload in captured
            )
            assert [
                payload["method"]
                for _, topic, payload in captured
                if topic == "moonraker.notification"
            ] == ["notify_filelist_changed"]
            assert len({request["id"] for request in requests}) == len(requests)
            logs = [
                record
                for record in caplog.records
                if record.name == "test.moonraker" and hasattr(record, "direction")
            ]
            assert {record.direction for record in logs} == {"send", "receive"}
            assert {record.event for record in logs} == {
                "printer.objects.subscribe",
                "notify_gcode_response",
            }
            formatted = "\n".join(AgentFormatter().format(record) for record in logs)
            assert "instance-one" in formatted and "[redacted]" in formatted
            assert "top-secret" not in formatted
        finally:
            await stop(task)
        assert not client.connected
        assert client.pending == {}


async def test_disconnect_reconnect_clears_old_snapshot_and_pending_requests():
    captured = []
    connections = 0
    second_online = asyncio.Event()
    first_online = asyncio.Event()
    drop = asyncio.Event()
    never_received = asyncio.Event()

    async def server(socket):
        nonlocal connections
        connections += 1
        number = connections
        async for raw in socket:
            data = json.loads(raw)
            if data["method"] == "never":
                never_received.set()
                await drop.wait()
                await socket.close()
                return
            result = (
                {"objects": ["extruder"]}
                if data["method"] == "printer.objects.list"
                else {
                    "status": {
                        "extruder": {"temperature": 200, "target": 210}
                        if number == 1
                        else {"temperature": 30}
                    },
                    "eventtime": number,
                }
            )
            await socket.send(
                json.dumps({"jsonrpc": "2.0", "id": data["id"], "result": result})
            )

    async def emit(_kind, topic, payload):
        captured.append((topic, payload))
        if topic == "moonraker.connection" and payload["state"] == "online":
            (first_online if connections == 1 else second_online).set()

    async with serve(server, "127.0.0.1", 0) as listener:
        client = socket_client(
            f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
        )
        task = asyncio.create_task(client.run(emit))
        try:
            await asyncio.wait_for(first_online.wait(), 3)
            request = asyncio.create_task(client.request("never"))
            await asyncio.wait_for(never_received.wait(), 3)
            drop.set()
            with pytest.raises(ConnectionError):
                await asyncio.wait_for(request, 3)
            await asyncio.wait_for(second_online.wait(), 5)
            statuses = [
                payload for topic, payload in captured if topic == "moonraker.status"
            ]
            assert statuses[-1]["status"]["extruder"] == {"temperature": 30}
            assert any(
                topic == "moonraker.connection" and payload["state"] == "offline"
                for topic, payload in captured
            )
        finally:
            await stop(task)
        assert client.pending == {}


async def test_timeout_cleanup_and_capture_independent_of_logs(caplog):
    class SilentSocket:
        async def send(self, _raw):
            return None

    client = socket_client(
        "https://host/proxy",
        request_timeout=1,
        capture_events=[],
        logging={"send": True, "receive": False, "events": []},
    )
    client.socket = SilentSocket()
    caplog.set_level(logging.INFO, logger="test.moonraker")
    with pytest.raises(TimeoutError):
        await client.request("printer.info")
    assert client.pending == {}
    assert not any(hasattr(record, "direction") for record in caplog.records)
    emitted = []

    async def emit(*values):
        emitted.append(values)

    await client._handle(
        {
            "method": "notify_status_update",
            "params": [{"extruder": {"temperature": 100}}, 1],
        },
        emit,
    )
    assert emitted == []
    assert client.snapshot == {}
    assert websocket_url("https://host:443/proxy/") == "wss://host:443/proxy/websocket"
    error = RuntimeError("redirect")
    assert DirectConnect("ws://host").process_redirect(error) is error


@pytest.mark.parametrize(
    "config",
    [
        {"url": "http://host"},
        {"url": "ws://user:password@host"},
        {"capture_events": ["invalid name"]},
        {"logging": {"events": [""]}},
        {"objects": {"": None}},
        {"objects": {"extruder": [""]}},
        {"status_interval": 0},
    ],
)
async def test_invalid_socket_configuration(config):
    with pytest.raises(ValidationError):
        WebSocketConfig.model_validate(config)


async def test_two_printers_keep_requests_state_and_credentials_isolated():
    online = {"one": asyncio.Event(), "two": asyncio.Event()}
    snapshots = {}
    received = {}

    async def server(socket):
        name = socket.request.path.split("/")[1]
        assert socket.request.headers["X-Api-Key"] == name + "-key"
        async for raw in socket:
            message = json.loads(raw)
            received.setdefault(name, []).append(message["id"])
            result = (
                {"objects": ["extruder"]}
                if message["method"] == "printer.objects.list"
                else {
                    "status": {
                        "extruder": {"temperature": 100 if name == "one" else 200}
                    },
                    "eventtime": 1,
                }
            )
            await socket.send(
                json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result})
            )

    async def emit(_kind, topic, payload):
        name = payload["printer_id"]
        if topic == "moonraker.status":
            snapshots[name] = payload["status"]
        if topic == "moonraker.connection" and payload["state"] == "online":
            online[name].set()

    async with serve(server, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        clients = [
            MoonrakerSocket(
                WebSocketConfig(),
                base_url=f"http://127.0.0.1:{port}/{name}",
                api_key=name + "-key",
                printer_id=name,
                printer_version=1,
                variant="default",
                logger=logging.getLogger("test.moonraker"),
            )
            for name in online
        ]
        tasks = [asyncio.create_task(client.run(emit)) for client in clients]
        try:
            await asyncio.wait_for(
                asyncio.gather(*(ready.wait() for ready in online.values())), 3
            )
            assert snapshots == {
                "one": {"extruder": {"temperature": 100}},
                "two": {"extruder": {"temperature": 200}},
            }
            assert received == {"one": [1, 2], "two": [1, 2]}
            await stop(tasks[0])
            assert clients[1].connected
        finally:
            for task in tasks:
                await stop(task)
        assert all(not client.pending for client in clients)


async def test_capture_field_filter_and_default_logging_off(caplog):
    client = socket_client("http://host", objects={"extruder": ["temperature"]})
    caplog.set_level(logging.DEBUG, logger="test.moonraker")
    client._log("send", "printer.info", {"api_key": "top-secret"})
    client._log("receive", "notify_status_update", {})
    assert not any(hasattr(record, "direction") for record in caplog.records)
    captured = []

    async def emit(*values):
        captured.append(values)

    await client._handle(
        {
            "method": "notify_status_update",
            "params": [
                {"extruder": {"temperature": 200, "target": 210}, "box": {"slots": []}},
                10,
            ],
        },
        emit,
    )
    assert captured[0][2]["status"] == {"extruder": {"temperature": 200}}
    await client._handle(
        {
            "method": "notify_status_update",
            "params": [{"extruder": {"temperature": 100}}, 9],
        },
        emit,
    )
    assert client.snapshot == {"extruder": {"temperature": 200}}


async def test_status_logging_requires_explicit_selection(caplog):
    client = socket_client("http://host")
    caplog.set_level(logging.INFO, logger="test.moonraker")
    client.config.logging.receive = True
    client._log("receive", "notify_status_update", {})
    assert not caplog.records
    client._log("receive", "notify_klippy_ready", {})
    assert len(caplog.records) == 1
    client.config.logging.events = ["notify_status_update"]
    client._log("receive", "notify_status_update", {})
    assert len(caplog.records) == 2


async def test_tool_changes_bypass_throttle_and_preserve_partial_status():
    from unittest.mock import AsyncMock

    client = socket_client("http://host", status_interval=60)
    emit = AsyncMock()
    assert client.objects["toolhead"] == ["extruder"]
    await client._handle(
        {
            "method": "notify_status_update",
            "params": [
                {
                    "toolhead": {"extruder": "extruder", "position": [1, 2, 3]},
                    "print_stats": {"filament_used": 10},
                },
                1,
            ],
        },
        emit,
    )
    assert emit.call_count == 1
    await client._handle(
        {
            "method": "notify_status_update",
            "params": [
                {"print_stats": {"filament_used": 20}},
                2,
            ],
        },
        emit,
    )
    assert emit.call_count == 1
    await client._handle(
        {
            "method": "notify_status_update",
            "params": [
                {"toolhead": {"extruder": "extruder1"}},
                3,
            ],
        },
        emit,
    )
    assert emit.call_count == 2
    snapshot = emit.call_args.args[2]["status"]
    assert snapshot["toolhead"] == {"extruder": "extruder1"}
    assert snapshot["print_stats"]["filament_used"] == 20
    await client._handle(
        {
            "method": "notify_status_update",
            "params": [
                {"toolhead": {"extruder": "extruder"}},
                2,
            ],
        },
        emit,
    )
    assert emit.call_count == 2


async def test_structured_payload_logging_is_redacted_and_bounded(caplog):
    client = socket_client(
        "http://host",
        logging={"receive": True, "payload": True, "events": ["printer.info"]},
    )
    caplog.set_level(logging.INFO, logger="test.moonraker")
    client._log(
        "receive",
        "printer.info",
        {
            "result": {
                "api_key": "top-secret",
                "values": [1, True, None],
                "message": "top-secret",
                "bad": float("nan"),
            }
        },
    )
    entry = json.loads(AgentFormatter().format(caplog.records[-1]))
    assert entry["ws_payload"]["result"] == {
        "api_key": "[redacted]",
        "values": [1, True, None],
        "message": "[redacted]",
        "bad": None,
    }
    assert "top-secret" not in json.dumps(entry)
    client._log("receive", "printer.info", {"result": {"text": "x" * 10000}})
    payload = json.loads(AgentFormatter().format(caplog.records[-1]))["ws_payload"]
    assert payload["truncated"] is True and payload["size_bytes"] > 4096


async def test_nested_cfs_changes_preserve_slots_and_bypass_throttle():
    from unittest.mock import AsyncMock

    client = socket_client("http://host", status_interval=60)
    emit = AsyncMock()

    async def update(box, at):
        await client._handle(
            {"method": "notify_status_update", "params": [{"box": box}, at]}, emit
        )

    await update(
        {
            "state": "connect",
            "enable": 1,
            "filament": 1,
            "last_tnn": "T1A",
            "T1": {"state": "connect", "filament": "A", "material_id": ["100003"]},
        },
        1,
    )
    await update({"T1": {"temperature": "30"}}, 2)
    assert emit.call_count == 1
    await update({"T1": {"filament": "B"}}, 3)
    assert emit.call_count == 2
    slot = emit.call_args.args[2]["status"]["box"]["T1"]
    assert slot["material_id"] == ["100003"] and slot["filament"] == "B"
    await update({"enable": 0}, 4)
    assert emit.call_count == 3


@pytest.mark.parametrize("code", [-32601, -32603])
async def test_discovery_fallback_only_for_missing_method(code):
    captured = []

    async def server(socket):
        async for raw in socket:
            request = json.loads(raw)
            captured.append(request)
            if request["method"] == "printer.objects.list":
                await socket.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": request["id"],
                            "error": {"code": code, "message": "private remote detail"},
                        }
                    )
                )
            else:
                await socket.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": request["id"],
                            "result": {
                                "status": {"toolhead": {"extruder": "extruder"}},
                                "eventtime": 1,
                            },
                        }
                    )
                )

    async with serve(server, "127.0.0.1", 0) as listener:
        from unittest.mock import AsyncMock

        port = listener.sockets[0].getsockname()[1]
        client = socket_client(f"http://127.0.0.1:{port}")
        async with DirectConnect(client.url, proxy=None) as socket:
            client.socket = socket
            receiver = asyncio.create_task(client._receive(socket, asyncio.Queue()))
            try:
                if code == -32601:
                    await client._subscribe(AsyncMock())
                    assert captured[-1]["method"] == "printer.objects.subscribe"
                    assert captured[-1]["params"]["objects"]["box"] is None
                    assert client.snapshot["toolhead"]["extruder"] == "extruder"
                else:
                    with pytest.raises(RpcError) as error:
                        await client._subscribe(AsyncMock())
                    assert error.value.code == code
                    assert len(captured) == 1
            finally:
                await stop(receiver)


@pytest.mark.parametrize("estimate", [3600, None, -1, True, float("inf"), "3600"])
async def test_print_metadata_duration(estimate):
    from unittest.mock import AsyncMock

    client = socket_client("http://printer")
    client.request = AsyncMock(return_value={"estimated_time": estimate})
    emit = AsyncMock()

    async def update(stats):
        await client._handle(
            {"method": "notify_status_update", "params": [{"print_stats": stats}]},
            emit,
        )
        await client._flush(emit, force=True)

    await update({"filename": "first.gcode", "state": "printing"})
    expected = 3600 if type(estimate) is int and estimate == 3600 else None
    assert emit.call_args.args[2]["estimated_duration"] == expected
    client.request.assert_awaited_once_with(
        "server.files.metadata", {"filename": "first.gcode"}
    )
    await update({"print_duration": 60})
    assert client.request.await_count == 1
    assert emit.call_args.args[2]["estimated_duration"] == expected
    client.request.side_effect = RpcError("No metadata")
    await update({"filename": "second.gcode"})
    assert emit.call_args.args[2]["estimated_duration"] is None
    client.request.side_effect = None
    client.request.return_value = {"estimated_time": 7200}
    await update({"state": "complete"})
    await update({"state": "printing"})
    assert emit.call_args.args[2]["estimated_duration"] == 7200
    await update({"filename": "", "state": "standby"})
    assert emit.call_args.args[2]["estimated_duration"] is None


async def test_layer_and_object_updates_preserve_total_layers():
    from unittest.mock import AsyncMock

    client = socket_client("http://printer")
    emit = AsyncMock()
    for status in (
        {
            "print_stats": {"info": {"current_layer": 1, "total_layer": 100}},
            "exclude_object": {"current_object": "part_1"},
        },
        {
            "print_stats": {"info": {"current_layer": 2}},
            "exclude_object": {"current_object": "part_2"},
        },
    ):
        await client._handle(
            {"method": "notify_status_update", "params": [status]}, emit
        )
    await client._flush(emit, force=True)
    status = emit.call_args.args[2]["status"]
    assert status["print_stats"]["info"] == {"current_layer": 2, "total_layer": 100}
    assert status["exclude_object"]["current_object"] == "part_2"


@pytest.mark.parametrize("custom", [False, True])
async def test_discover_temperature_objects(custom):
    from unittest.mock import AsyncMock

    client = socket_client(
        "http://printer", **({"objects": {"extruder": None}} if custom else {})
    )
    names = [
        "extruder",
        "extruder1",
        "temperature_sensor mcu",
        "heater_generic chamber",
        "temperature_fan host",
        "gcode_macro TEST",
    ]
    client.request = AsyncMock(
        side_effect=[
            {"objects": names},
            {"status": {name: {"temperature": 40} for name in names}, "eventtime": 1},
        ]
    )
    emit = AsyncMock()
    await client._subscribe(emit)
    subscribed = client.request.call_args.args[1]["objects"]
    expected = {"extruder"} if custom else set(names[:-1])
    assert set(subscribed) == expected
    assert set(emit.call_args.args[2]["status"]) == expected

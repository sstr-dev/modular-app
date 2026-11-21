import asyncio
import json
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from agent.commands import CommandProcessor
from agent.logging import AgentFormatter, EventFilter
from agent.processor import MessageProcessor
from agent.schemas import (
    AgentConfiguration,
    AgentMessage,
    CommandMessage,
    ConfigurationMessage,
    decode_backend_message,
)
from agent.transport import AgentTransport

pytestmark = pytest.mark.anyio


def message(kind, **data):
    return {"version": 1, "id": str(uuid.uuid4()), "type": kind, **data}


def command(**changes):
    return CommandMessage.model_validate(
        message(
            "command",
            topic="system.ping",
            payload={},
            expires_at=(datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
        )
        | changes
    )


def setup():
    module = SimpleNamespace(execute=AsyncMock(return_value={"pong": True}))
    modules = SimpleNamespace(
        configured=True,
        configuration=AgentConfiguration(),
        instances={None: module},
        registry={},
        emit=None,
        wait_transfers=AsyncMock(),
        build_modules=Mock(return_value={}),
        apply=AsyncMock(),
    )
    commands = CommandProcessor(modules)
    settings = SimpleNamespace(max_message_bytes=65536, send_timeout_seconds=1)
    processor = MessageProcessor(modules, commands, AsyncMock(), settings)
    return processor, commands, modules


@pytest.mark.parametrize(
    "changes",
    [
        {"version": True},
        {"version": 2},
        {"id": "invalid"},
        {"type": "other"},
        {"unexpected": "field"},
        {"expires_at": "2026-01-01T12:00:00"},
        {"topic": "invalid"},
        {"payload": {"value": float("nan")}},
    ],
)
async def test_decode_rejects_invalid_commands(changes):
    raw = command().model_dump(mode="json") | changes
    with pytest.raises(ValueError):
        decode_backend_message(json.dumps(raw), 65536)


async def test_decode_limits_and_ack_validation():
    raw = json.dumps(message("ack", reply_to=str(uuid.uuid4()), accepted=True))
    assert decode_backend_message(raw, 65536).accepted is True
    for invalid, limit in ((raw.encode(), 65536), (raw, 1), ("[]", 65536)):
        with pytest.raises(ValueError):
            decode_backend_message(invalid, limit)
    with pytest.raises(ValueError):
        decode_backend_message(raw.replace("true", '"true"'), 65536)


async def test_config_rejection_and_unchanged_config():
    processor, _, modules = setup()
    async with asyncio.TaskGroup() as tasks:
        await processor.process(
            ConfigurationMessage.model_validate(
                message("config", revision=1, configuration={"heartbeat_seconds": 0})
            ),
            tasks,
        )
        await processor.config_task
        assert (await processor.outgoing.get())["type"] == "config.rejected"
        assert not processor.ready
        await processor.process(
            ConfigurationMessage.model_validate(
                message("config", revision=2, configuration={})
            ),
            tasks,
        )
        await processor.config_task
        assert (await processor.outgoing.get())["type"] == "config.applied"
        assert processor.ready
        modules.apply.assert_not_awaited()


async def test_commands_require_config_and_deduplicate_across_sessions():
    processor, commands, modules = setup()
    request = command()
    async with asyncio.TaskGroup() as tasks:
        with pytest.raises(ValueError, match="before configuration"):
            await processor.process(request, tasks)
        processor.ready = True
        await processor.process(request, tasks)
        await commands.wait_idle()
        response = commands.results[str(request.id)]["response"]
        assert AgentMessage.model_validate(response).status == "succeeded"
        reconnected = MessageProcessor(
            modules, commands, AsyncMock(), processor.settings
        )
        reconnected.ready = True
        await reconnected.process(request, tasks)
        await commands.wait_idle()
        modules.instances[None].execute.assert_awaited_once()
        pump = asyncio.create_task(reconnected.results())
        try:
            resent = await asyncio.wait_for(reconnected.outgoing.get(), 1)
            assert resent == response
            await reconnected.process(
                decode_backend_message(
                    json.dumps(message("ack", reply_to=resent["id"], accepted=True)),
                    65536,
                ),
                tasks,
            )
            assert not commands.results[str(request.id)]["pending"]
        finally:
            pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump
        with pytest.raises(ValueError, match="reused"):
            commands.submit(request.model_copy(update={"payload": {"changed": True}}))


async def test_config_waiter_cancellation_does_not_cancel_running_command():
    processor, commands, modules = setup()
    started, finish = asyncio.Event(), asyncio.Event()

    async def execute(*_args):
        started.set()
        await finish.wait()
        return {"done": True}

    modules.instances[None].execute = AsyncMock(side_effect=execute)
    request = command()
    commands.submit(request)
    await asyncio.wait_for(started.wait(), 1)
    try:
        async with asyncio.TaskGroup() as tasks:
            await processor.process(
                ConfigurationMessage.model_validate(
                    message(
                        "config", revision=3, configuration={"heartbeat_seconds": 10}
                    )
                ),
                tasks,
            )
            await asyncio.sleep(0)
            reply_id = uuid.uuid4()
            commands.results["previous"] = {"pending": True}
            processor.pending_results[reply_id] = "previous"
            await processor.process(
                decode_backend_message(
                    json.dumps(message("ack", reply_to=str(reply_id), accepted=True)),
                    65536,
                ),
                tasks,
            )
            assert not commands.results["previous"]["pending"]
            processor.config_task.cancel()
        assert str(request.id) in commands.running
        finish.set()
        await commands.wait_idle()
        assert commands.results[str(request.id)]["response"]["status"] == "succeeded"
        modules.apply.assert_not_awaited()
    finally:
        await commands.close()


async def test_command_deadline_respects_timezone_offset():
    _, commands, modules = setup()
    expired = command(
        expires_at=(datetime.now(UTC) - timedelta(seconds=10)).astimezone(
            timezone(timedelta(hours=2))
        )
    )
    commands.submit(expired)
    await commands.wait_idle()
    assert commands.results[str(expired.id)]["response"]["status"] == "failed"
    modules.instances[None].execute.assert_not_awaited()


async def test_transport_decodes_sends_and_detaches_on_disconnect():
    processor, commands, modules = setup()
    queue = asyncio.Queue()
    sent = asyncio.Queue()

    async def receive():
        value = await queue.get()
        if value is None:
            raise OSError("Disconnected")
        return value

    async def send(raw):
        await sent.put(json.loads(raw))

    socket = SimpleNamespace(recv=receive, send=send)
    transport = AgentTransport(
        socket, modules, commands, AsyncMock(), processor.settings
    )
    task = asyncio.create_task(transport.run())
    try:
        await queue.put(json.dumps(message("config", revision=1, configuration={})))
        kinds = set()
        hello = None
        while "config.applied" not in kinds:
            sent_message = await asyncio.wait_for(sent.get(), 2)
            kinds.add(sent_message["type"])
            if sent_message["type"] == "hello":
                hello = sent_message
        assert hello is not None
        assert hello["payload"]["agent_version"]
        assert modules.emit is not None
        await queue.put(None)
        with pytest.raises(ExceptionGroup):
            await task
        assert modules.emit is None
        assert transport.processor.config_task.done()
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await commands.close()


async def test_real_modules_apply_cache_and_execute(tmp_path):
    from agent.database import Cache
    from agent.module_manager import ModuleManager

    async with Cache(tmp_path / "cache.sqlite3") as cache:
        modules = ModuleManager(cache, transfer_directory=tmp_path / "transfers")
        commands = CommandProcessor(modules)
        namespace = cache.namespace("config")
        processor = MessageProcessor(
            modules, commands, namespace, SimpleNamespace(max_message_bytes=65536)
        )
        try:
            async with asyncio.TaskGroup() as tasks:
                await processor.process(
                    ConfigurationMessage.model_validate(
                        message("config", revision=4, configuration={})
                    ),
                    tasks,
                )
                await processor.config_task
                assert processor.ready and modules.configured
                assert (await namespace.get("applied"))["revision"] == 4
                request = command()
                await processor.process(request, tasks)
                await commands.wait_idle()
                result = commands.results[str(request.id)]["response"]
                assert result["status"] == "succeeded"
                assert result["payload"]["pong"] is True
        finally:
            await commands.close()
            await modules.close()


async def test_decode_rejects_overflowing_json_numbers():
    raw = json.dumps(command().model_dump(mode="json"))
    raw = raw.replace('"payload": {}', '"payload": {"value": 1e999}')
    with pytest.raises(ValueError, match="Non-finite"):
        decode_backend_message(raw, 65536)


async def test_session_refresh_requires_matching_confirmation():
    processor, commands, _ = setup()
    task = asyncio.create_task(processor.refresh_session(interval=0, timeout=1))
    try:
        request = await asyncio.wait_for(processor.outgoing.get(), 1)
        assert request["type"] == "session.refresh"
        async with asyncio.TaskGroup() as tasks:
            await processor.process(
                decode_backend_message(
                    json.dumps(
                        message("ack", reply_to=str(uuid.uuid4()), accepted=True)
                    ),
                    65536,
                ),
                tasks,
            )
            assert not processor.refresh_confirmed.is_set()
            await processor.process(
                decode_backend_message(
                    json.dumps(message("ack", reply_to=request["id"], accepted=True)),
                    65536,
                ),
                tasks,
            )
            assert processor.refresh_confirmed.is_set()
        next_request = await asyncio.wait_for(processor.outgoing.get(), 1)
        assert next_request["id"] != request["id"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await commands.close()


async def test_session_refresh_missing_confirmation_times_out():
    processor, commands, _ = setup()
    try:
        with pytest.raises(TimeoutError):
            await processor.refresh_session(interval=0, timeout=0.01)
        assert processor.refresh_id is None
    finally:
        await commands.close()


async def test_session_refresh_rejection_fails_connection():
    processor, commands, _ = setup()
    processor.refresh_id = uuid.uuid4()
    try:
        with pytest.raises(ValueError, match="Session refresh rejected"):
            await processor.process(
                decode_backend_message(
                    json.dumps(
                        message(
                            "ack", reply_to=str(processor.refresh_id), accepted=False
                        )
                    ),
                    65536,
                ),
                None,
            )
    finally:
        await commands.close()


@pytest.mark.parametrize("accepted", [False, True])
@pytest.mark.parametrize(
    "kind, data",
    [
        ("event", {"topic": "printer.status", "revision": 3}),
        ("heartbeat", {}),
        ("command.result", {"command_id": str(uuid.uuid4()), "status": "failed"}),
    ],
)
async def test_ack_metadata_and_sender(accepted, kind, data, caplog):
    processor, commands, modules = setup()
    sent = asyncio.Event()
    socket = SimpleNamespace(send=AsyncMock(side_effect=lambda _: sent.set()))
    transport = AgentTransport(
        socket, modules, commands, AsyncMock(), processor.settings
    )
    processor = transport.processor
    await processor.enqueue(kind, payload={"secret": "must-not-be-logged"}, **data)
    sender = asyncio.create_task(transport.sender())
    try:
        await asyncio.wait_for(sent.wait(), 1)
        raw = json.loads(socket.send.call_args.args[0])
        message_id = uuid.UUID(raw["id"])
        assert message_id in processor.pending_messages
        async with asyncio.TaskGroup() as tasks:
            await processor.process(
                decode_backend_message(
                    json.dumps(message("ack", reply_to=raw["id"], accepted=accepted)),
                    65536,
                ),
                tasks,
            )
        assert not processor.pending_messages
        if accepted:
            assert not caplog.records
        else:
            (record,) = caplog.records
            entry = json.loads(AgentFormatter().format(record))
            assert entry["message"] == "Backend rejected a message"
            assert entry["level"] == "WARNING"
            assert entry["message_type"] == kind
            for field in ("topic", "revision"):
                if field in data:
                    assert entry[field] == str(data[field])
                else:
                    assert field not in entry
            assert "must-not-be-logged" not in str(record.__dict__)
            assert "payload" not in entry
            assert EventFilter(False).filter(record)
    finally:
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)


async def test_pending_message_limit_and_unknown_ack(caplog):
    processor, _, _ = setup()
    first = processor.message("heartbeat")
    processor.track_message(first)
    for _ in range(processor.MAX_PENDING_MESSAGES):
        latest = processor.message("heartbeat")
        processor.track_message(latest)
    assert len(processor.pending_messages) == processor.MAX_PENDING_MESSAGES
    assert uuid.UUID(first["id"]) not in processor.pending_messages
    assert uuid.UUID(latest["id"]) in processor.pending_messages
    async with asyncio.TaskGroup() as tasks:
        await processor.process(
            decode_backend_message(
                json.dumps(message("ack", reply_to=first["id"], accepted=False)), 65536
            ),
            tasks,
        )
    assert caplog.records[0].message == "Backend rejected a message"
    assert not hasattr(caplog.records[0], "message_type")
    assert len(processor.pending_messages) == processor.MAX_PENDING_MESSAGES


def test_agent_version_sources(monkeypatch):
    from agent import version

    monkeypatch.setenv("APP_VERSION", "1.2.3")
    assert version.agent_version() == "1.2.3"
    monkeypatch.delenv("APP_VERSION")
    monkeypatch.setattr(version, "version", lambda _name: "0.4.0")
    assert version.agent_version() == "0.4.0"

    def missing(_name):
        raise version.PackageNotFoundError

    monkeypatch.setattr(version, "version", missing)
    assert version.agent_version() == "dev"

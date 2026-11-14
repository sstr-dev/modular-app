import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.websockets import WebSocket

from agent import printers as agent_wire
from agent.modules import builtin_modules
from agent.modules.moonraker import MoonrakerModule
from app.api.rpc import Connection
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.main import app
from app.modules.agents.models import Agent
from app.modules.printers import control, wire
from app.modules.printers.models import Printer
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio


def source_job(identity="job1", status="completed"):
    return {
        "job_id": identity,
        "filename": "part.gcode",
        "status": status,
        "start_time": 1700000000,
        "end_time": None,
        "print_duration": 123.5,
        "total_duration": 150,
        "filament_used": 1234.5,
        "metadata": {"private": "never-forward"},
        "user": "private-user",
    }


def module(printer_id):
    result = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("history-test")),
        {
            "printer_id": str(printer_id),
            "printer_version": 1,
            "provider_parms": {"url": "http://printer"},
        },
    )
    result.websocket.socket = object()
    result.websocket.request = AsyncMock(
        return_value={
            "count": 2,
            "jobs": [source_job(), source_job("job2", "klippy_disconnect")],
        }
    )
    return result


async def test_history_contract_and_normalization():
    assert (
        agent_wire.PrinterHistory.model_json_schema()
        == wire.PrinterHistory.model_json_schema()
    )
    assert (
        agent_wire.PrinterHistoryRequest.model_json_schema()
        == wire.PrinterHistoryRequest.model_json_schema()
    )
    assert "moonraker.history" in builtin_modules()["moonraker"].actions
    provider = module(uuid.uuid4())
    payload = await provider.execute("moonraker.history", {"skip": 10, "limit": 1})
    result = wire.PrinterHistory.model_validate(payload)
    assert result.skip == 10 and result.has_more and len(result.data) == 1
    assert result.data[0].state == "completed"
    assert result.data[0].started_at.endswith("+00:00")
    assert result.data[0].finished_at is None
    assert result.data[0].filament_used_mm == 1234.5
    assert "never-forward" not in json.dumps(
        payload
    ) and "private-user" not in json.dumps(payload)
    provider.websocket.request.assert_awaited_once_with(
        "server.history.list", {"start": 10, "limit": 2, "order": "desc"}
    )
    payload = await provider.execute("moonraker.history", {})
    assert payload["data"][1]["state"] == "interrupted" and not payload["has_more"]
    for params in (
        {"limit": 0},
        {"limit": 51},
        {"skip": -1},
        {"limit": True},
        {"extra": 1},
    ):
        with pytest.raises(ValidationError):
            await provider.execute("moonraker.history", params)
    # Without a WebSocket, history falls back to Moonraker's REST API.
    provider.websocket.socket = None
    provider._rest = AsyncMock(return_value={"jobs": [source_job()]})
    payload = await provider.execute("moonraker.history", {})
    assert payload["data"][0]["state"] == "completed"
    provider._rest.assert_awaited_once_with(
        "GET", "/server/history/list", {"start": 0, "limit": 21, "order": "desc"}
    )


@pytest.fixture
async def assigned(db, db_engine, monkeypatch):
    printer = Printer(name="History", provider="moonraker")
    db.add(printer)
    await db.flush()
    instance_id = uuid.uuid4()
    agent = Agent(
        name="History agent",
        applied_revision=1,
        session_id=uuid.uuid4(),
        credential_hash="test-credential-hash",
        capabilities={"moonraker": ["moonraker.history"]},
        configuration={
            "instances": [
                {
                    "id": str(instance_id),
                    "plugin": "moonraker",
                    "config": {"printer_id": str(printer.id)},
                    "allowed_actions": ["moonraker.history"],
                }
            ]
        },
    )
    db.add(agent)
    await db.commit()
    provider = module(printer.id)
    records = {}
    store = SimpleNamespace()
    store.presence = AsyncMock(
        return_value=[
            {"session_id": str(agent.session_id), "at": get_datetime_utc().isoformat()}
        ]
    )

    async def enqueue(agent_id, command, generation):
        assert agent_id == agent.id and generation == agent.credential_hash
        assert command.device_id == instance_id and command.topic == "moonraker.history"
        payload = await provider.execute(command.topic, command.payload)
        records[str(command.id)] = {"record": {"state": "succeeded", "result": payload}}

    store.enqueue = AsyncMock(side_effect=enqueue)

    async def commands(_agent_id, operation):
        return operation(records, get_datetime_utc())

    store.commands = AsyncMock(side_effect=commands)

    @asynccontextmanager
    async def communication_store():
        yield store

    monkeypatch.setattr(control, "communication_store", communication_store)
    return SimpleNamespace(
        printer=printer,
        agent=agent,
        store=store,
        provider=provider,
        records=records,
        factory=async_sessionmaker(
            db_engine, class_=AsyncSession, expire_on_commit=False
        ),
    )


async def test_history_roundtrip_and_wrong_printer_result(assigned):
    result = await control.load_history(
        assigned.factory, assigned.printer.id, wire.PrinterHistoryRequest()
    )
    assert len(result.data) == 2 and result.printer_id == str(assigned.printer.id)
    assert assigned.store.enqueue.await_count == 1
    original = assigned.provider.execute

    async def spoof(*args):
        result = await original(*args)
        result["printer_id"] = str(uuid.uuid4())
        return result

    assigned.provider.execute = spoof
    with pytest.raises(DomainError, match="different request"):
        await control.load_history(
            assigned.factory, assigned.printer.id, wire.PrinterHistoryRequest()
        )


@pytest.mark.parametrize(
    "failure",
    ["offline", "unapplied", "denied", "unsupported", "stale_presence", "ambiguous"],
)
async def test_history_refuses_unavailable_or_unpermitted_agents(assigned, db, failure):
    if failure == "offline":
        assigned.store.presence.return_value = [None]
    elif failure == "stale_presence":
        assigned.store.presence.return_value[0]["at"] = (
            get_datetime_utc() - timedelta(minutes=2)
        ).isoformat()
    elif failure == "unapplied":
        assigned.agent.applied_revision = 0
    elif failure == "denied":
        config = json.loads(json.dumps(assigned.agent.configuration))
        config["instances"][0]["allowed_actions"] = []
        assigned.agent.configuration = config
    elif failure == "unsupported":
        assigned.agent.capabilities = {}
    else:
        db.add(
            Agent(
                name="Duplicate",
                applied_revision=1,
                configuration=assigned.agent.configuration,
            )
        )
    await db.commit()
    with pytest.raises(DomainError):
        await control.load_history(
            assigned.factory, assigned.printer.id, wire.PrinterHistoryRequest()
        )
    assigned.store.enqueue.assert_not_awaited()


@pytest.mark.usefixtures("client")
async def test_rpc_history_permissions_and_revocation(
    assigned, db, normal_user_token_headers
):
    socket = WebSocket(
        {
            "type": "websocket",
            "app": app,
            "scheme": "ws",
            "path": "/api/v1/rpc/ws",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
        },
        receive=AsyncMock(),
        send=AsyncMock(),
    )
    connection = Connection(socket)
    connection.token = normal_user_token_headers["Authorization"].split(" ", 1)[1]
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "printers.history",
        "params": {"printer_id": str(assigned.printer.id)},
    }
    assert (await connection.dispatch(request))["error"]["code"] == -32003
    assigned.store.enqueue.assert_not_awaited()
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in ("printers:details", "printers:read"):
        permission = Permission(key=key)
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()
    assert len((await connection.dispatch(request))["result"]["data"]) == 2
    original = assigned.provider.execute

    async def revoke(*args):
        user.is_active = False
        await db.commit()
        return await original(*args)

    assigned.provider.execute = revoke
    assert (await connection.dispatch(request))["error"]["code"] == -32001


async def test_history_timeout_and_assignment_change(assigned, db):
    assigned.store.commands.side_effect = TimeoutError
    with pytest.raises(DomainError, match="timed out"):
        await control.load_history(
            assigned.factory, assigned.printer.id, wire.PrinterHistoryRequest()
        )

    async def changed(_agent_id, operation):
        assigned.printer.version += 1
        await db.commit()
        return operation(assigned.records, get_datetime_utc())

    assigned.store.commands.side_effect = changed
    with pytest.raises(DomainError, match="assignment changed"):
        await control.load_history(
            assigned.factory, assigned.printer.id, wire.PrinterHistoryRequest()
        )


async def test_history_empty_and_invalid_source():
    provider = module(uuid.uuid4())
    provider.websocket.request.return_value = {"jobs": []}
    result = wire.PrinterHistory.model_validate(
        await provider.execute("moonraker.history", {})
    )
    assert result.data == [] and not result.has_more
    provider.websocket.request.return_value = {"jobs": [None]}
    with pytest.raises(ValueError, match="Invalid history job"):
        await provider.execute("moonraker.history", {})

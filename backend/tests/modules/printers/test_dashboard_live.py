import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import update

from app.main import app
from app.modules.agents import store as stores
from app.modules.agents.config import get_settings
from app.modules.printers.dashboard.live import update_frame
from app.modules.printers.models import Printer
from app.modules.users.models import User

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("redis_available")]


@pytest.fixture(autouse=True)
async def printer_access(db, normal_user_token_headers):  # noqa: ARG001
    from sqlmodel import select

    from app.modules.rbac.models import Permission, UserPermission
    from app.modules.users.models import User

    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in ("printers:read", "printers:details"):
        permission = Permission(key=key, category="printers")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


@asynccontextmanager
async def connection(origin=None):
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": "/api/v1/rpc/ws",
        "raw_path": b"/api/v1/rpc/ws",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver")]
        + ([(b"origin", origin.encode())] if origin else []),
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
        "subprotocols": [],
    }
    await incoming.put({"type": "websocket.connect"})
    task = asyncio.create_task(app(scope, incoming.get, outgoing.put))
    try:
        yield incoming, outgoing
    finally:
        await incoming.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 5)


async def receive(outgoing):
    return await asyncio.wait_for(outgoing.get(), 5)


async def send(incoming, method, params=None, identity=1):
    await incoming.put(
        {
            "type": "websocket.receive",
            "text": json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": identity,
                    "method": method,
                    "params": params or {},
                }
            ),
        }
    )


async def authenticate(incoming, headers, outgoing):
    await send(
        incoming, "auth.login", {"token": headers["Authorization"].split(" ", 1)[1]}
    )
    response = json.loads((await receive(outgoing))["text"])
    if "error" in response:
        return response
    await send(incoming, "printers.subscribe", identity=2)
    response = json.loads((await receive(outgoing))["text"])
    assert response["result"]["subscription"]
    return response


@pytest.fixture
def isolated_store(monkeypatch):
    settings = get_settings().model_copy(
        update={"AGENT_COMMS_PREFIX": f"test-dashboard:{uuid.uuid4()}"}
    )
    monkeypatch.setattr(stores, "get_settings", lambda: settings)


@pytest.mark.usefixtures("client")
@pytest.mark.parametrize(
    ("allowed", "origin", "accepted"),
    [
        ("*", "http://localhost:5173", True),
        ("http://localhost:5173", "http://localhost:5173", True),
        ("http://localhost:5173", "https://untrusted.example", False),
        ("", "http://testserver", True),
    ],
)
async def test_rpc_browser_origin(monkeypatch, allowed, origin, accepted):
    from app.api import rpc

    settings = rpc.get_app_settings().model_copy(update={"CORS_ORIGINS": allowed})
    monkeypatch.setattr(rpc, "get_app_settings", lambda: settings)
    async with connection(origin=origin) as (incoming, outgoing):
        response = await receive(outgoing)
        assert response["type"] == (
            "websocket.accept" if accepted else "websocket.close"
        )
        if accepted:
            await send(incoming, "system.ping")
            response = json.loads((await receive(outgoing))["text"])
            assert response["error"]["code"] == -32001


@pytest.mark.usefixtures("client", "isolated_store")
async def test_stream_snapshot_cross_connection_changes_and_revocation(
    normal_user_token_headers, db
):
    printer = Printer(
        name="Live",
        provider="moonraker",
        provider_parms={"api_key": "secret-key", "url": "http://private"},
    )
    db.add(printer)
    await db.commit()
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await authenticate(incoming, normal_user_token_headers, outgoing)
        initial = json.loads((await receive(outgoing))["text"])["params"]
        assert initial["type"] == "snapshot" and initial["data"][0]["name"] == "Live"
        assert "secret-key" not in json.dumps(
            initial
        ) and "http://private" not in json.dumps(initial)
        printer.name = "Changed"
        db.add(printer)
        await db.commit()
        async with stores.communication_store() as publisher:
            await publisher.notify_dashboard()
        changed = json.loads((await receive(outgoing))["text"])["params"]
        assert changed["type"] == "update" and changed["data"][0]["name"] == "Changed"
        await db.delete(printer)
        await db.commit()
        async with stores.communication_store() as publisher:
            await publisher.notify_dashboard()
        removed = json.loads((await receive(outgoing))["text"])["params"]
        assert removed["removed"] == [str(printer.id)] and removed["count"] == 0
        await db.exec(
            update(User).where(User.is_superuser.is_(False)).values(is_active=False)
        )
        await db.commit()
        async with stores.communication_store() as publisher:
            await publisher.notify_dashboard()
        assert (
            json.loads((await receive(outgoing))["text"])["method"]
            == "subscriptions.error"
        )
        assert (await receive(outgoing))["code"] == 1008


@pytest.mark.usefixtures("client")
async def test_stream_rejects_invalid_auth_and_origin(monkeypatch):
    from app.api import rpc

    settings = rpc.get_app_settings().model_copy(update={"CORS_ORIGINS": ""})
    monkeypatch.setattr(rpc, "get_app_settings", lambda: settings)
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        result = await authenticate(
            incoming, {"Authorization": "Bearer invalid"}, outgoing
        )
        assert result["error"]["code"] == -32001
    async with connection(origin="https://untrusted.example") as (_, outgoing):
        assert (await receive(outgoing))["code"] == 1008


@pytest.mark.usefixtures("client", "isolated_store")
async def test_stream_reconnect_gets_full_snapshot(normal_user_token_headers):
    for _ in range(2):
        async with connection() as (incoming, outgoing):
            assert (await receive(outgoing))["type"] == "websocket.accept"
            await authenticate(incoming, normal_user_token_headers, outgoing)
            assert (
                json.loads((await receive(outgoing))["text"])["params"]["type"]
                == "snapshot"
            )


async def test_delta_preserves_order_and_only_sends_changes():
    previous = {
        "data": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
        "count": 2,
        "live_available": True,
    }
    current = {
        "data": [{"id": "b", "name": "B"}, {"id": "c", "name": "C"}],
        "count": 2,
        "live_available": True,
    }
    delta = update_frame(previous, current)
    assert delta["data"] == [{"id": "c", "name": "C"}]
    assert delta["removed"] == ["a"]
    assert delta["order"] == ["b", "c"]


@pytest.mark.usefixtures("client", "isolated_store")
async def test_stream_rejects_commands(normal_user_token_headers):
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await authenticate(incoming, normal_user_token_headers, outgoing)
        assert (
            json.loads((await receive(outgoing))["text"])["params"]["type"]
            == "snapshot"
        )
        await send(incoming, "printers.start", identity=3)
        result = json.loads((await receive(outgoing))["text"])
        # A subscription may send an empty reconciliation update first.
        while "id" not in result:
            result = json.loads((await receive(outgoing))["text"])
        assert result["id"] == 3 and result["error"]["code"] == -32601


@pytest.mark.usefixtures("client")
async def test_stream_store_outage_closes_for_retry(
    normal_user_token_headers, monkeypatch
):
    from redis.exceptions import ConnectionError

    from app.modules.printers.dashboard import live

    @asynccontextmanager
    async def unavailable():
        raise ConnectionError("Unavailable")
        yield

    monkeypatch.setattr(live, "communication_store", unavailable)
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await authenticate(incoming, normal_user_token_headers, outgoing)
        assert (await receive(outgoing))["code"] == 1013


@pytest.mark.usefixtures("client")
async def test_stream_rejects_binary_auth():
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await incoming.put({"type": "websocket.receive", "bytes": b"invalid"})
        assert (await receive(outgoing))["code"] == 1009


@pytest.mark.usefixtures("client")
async def test_rpc_errors_batch_notifications_and_permissions(
    normal_user_token_headers, monkeypatch
):
    from app.api import rpc

    called = False

    async def forbidden(_connection, _params):
        nonlocal called
        called = True
        return {}

    monkeypatch.setitem(
        rpc.methods,
        "test.restricted",
        rpc.Method(rpc.Params, forbidden, "admin:rbac_manage"),
    )
    async with connection() as (incoming, outgoing):
        await receive(outgoing)
        await send(incoming, "system.ping", identity="before-login")
        assert json.loads((await receive(outgoing))["text"])["error"]["code"] == -32001
        await send(
            incoming,
            "auth.login",
            {"token": normal_user_token_headers["Authorization"].split(" ", 1)[1]},
        )
        assert json.loads((await receive(outgoing))["text"])["result"]["version"] == 1
        requests = [
            {"jsonrpc": "2.0", "method": "system.ping"},
            {"jsonrpc": "2.0", "id": "ping", "method": "system.ping"},
            {
                "jsonrpc": "2.0",
                "id": "bad",
                "method": "printers.list",
                "params": {"limit": 101, "token": "must-not-leak"},
            },
            {"jsonrpc": "2.0", "id": "missing", "method": "unknown"},
            {"jsonrpc": "2.0", "id": "denied", "method": "test.restricted"},
        ]
        await incoming.put({"type": "websocket.receive", "text": json.dumps(requests)})
        raw = (await receive(outgoing))["text"]
        replies = {row["id"]: row for row in json.loads(raw)}
        assert len(replies) == 4
        assert replies["ping"]["result"] == {"pong": True}
        assert replies["bad"]["error"]["code"] == -32602
        assert replies["missing"]["error"]["code"] == -32601
        assert replies["denied"]["error"]["code"] == -32003
        assert not called and "must-not-leak" not in raw
        for raw, code in [
            ("{", -32700),
            ("[]", -32600),
            ('{"jsonrpc":"2.0","id":true,"method":"system.ping"}', -32600),
        ]:
            await incoming.put({"type": "websocket.receive", "text": raw})
            assert (
                json.loads((await receive(outgoing))["text"])["error"]["code"] == code
            )


@pytest.mark.usefixtures("client", "isolated_store")
async def test_rpc_unsubscribe_is_connection_scoped(normal_user_token_headers):
    async with connection() as (incoming, outgoing):
        await receive(outgoing)
        response = await authenticate(incoming, normal_user_token_headers, outgoing)
        identity = response["result"]["subscription"]
        await receive(outgoing)
        await send(
            incoming,
            "subscriptions.unsubscribe",
            {"subscription": identity},
            identity=3,
        )
        result = json.loads((await receive(outgoing))["text"])
        while "id" not in result:
            result = json.loads((await receive(outgoing))["text"])
        assert result["result"]["removed"] is True
        await send(
            incoming,
            "subscriptions.unsubscribe",
            {"subscription": identity},
            identity=4,
        )
        assert (
            json.loads((await receive(outgoing))["text"])["result"]["removed"] is False
        )


@pytest.mark.usefixtures("client", "isolated_store")
async def test_rpc_printer_permission_revocation(normal_user_token_headers, db):
    from sqlalchemy import delete
    from sqlmodel import select

    from app.modules.rbac.models import Permission, UserPermission

    db.add(
        Printer(name="Restricted", provider="moonraker", detected_version="firmware")
    )
    await db.commit()
    async with connection() as (incoming, outgoing):
        await receive(outgoing)
        await authenticate(incoming, normal_user_token_headers, outgoing)
        snapshot = json.loads((await receive(outgoing))["text"])
        assert snapshot["params"]["data"][0]["detected_version"] == "firmware"
        details = (
            await db.exec(
                select(Permission).where(Permission.key == "printers:details")
            )
        ).one()
        await db.exec(
            delete(UserPermission).where(UserPermission.permission_id == details.id)
        )
        await db.commit()
        async with stores.communication_store() as store:
            await store.notify_dashboard()
        update = json.loads((await receive(outgoing))["text"])
        assert update["params"]["data"][0]["detected_version"] is None
        await db.exec(delete(UserPermission))
        await db.commit()
        async with stores.communication_store() as store:
            await store.notify_dashboard()
        error = json.loads((await receive(outgoing))["text"])
        assert error["method"] == "subscriptions.error"
        for index, method in enumerate(("printers.list", "printers.subscribe"), 10):
            await send(incoming, method, identity=index)
            response = json.loads((await receive(outgoing))["text"])
            assert response["error"]["code"] == -32003


async def test_detail_filter_accepts_json_uuid():
    from app.modules.printers.dashboard.live import Filters

    printer_id = uuid.uuid4()
    assert (
        Filters.model_validate({"printer_id": str(printer_id)}).printer_id == printer_id
    )


@pytest.mark.parametrize(
    "params",
    [{"printer_id": "invalid"}, {"printer_id": 1}, {"skip": "0"}, {"limit": True}],
)
async def test_detail_filter_retains_strict_validation(params):
    from pydantic import ValidationError

    from app.modules.printers.dashboard.live import Filters

    with pytest.raises(ValidationError):
        Filters.model_validate(params)


@pytest.mark.usefixtures("client", "isolated_store")
async def test_detail_subscription_accepts_browser_printer_id(
    normal_user_token_headers, db
):
    printer = Printer(
        name="Detail", provider="moonraker", provider_parms={"url": "http://private"}
    )
    db.add(printer)
    await db.commit()
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await send(
            incoming,
            "auth.login",
            {"token": normal_user_token_headers["Authorization"].split(" ", 1)[1]},
        )
        assert "result" in json.loads((await receive(outgoing))["text"])
        await send(
            incoming, "printers.subscribe", {"printer_id": str(printer.id)}, identity=2
        )
        assert json.loads((await receive(outgoing))["text"])["result"]["subscription"]
        snapshot = json.loads((await receive(outgoing))["text"])["params"]
        assert [row["id"] for row in snapshot["data"]] == [str(printer.id)]
        await send(incoming, "system.ping", identity=3)
        assert json.loads((await receive(outgoing))["text"])["result"] == {"pong": True}

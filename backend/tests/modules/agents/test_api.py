import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, timedelta

import pytest
from sqlalchemy import update

from app.core.datetime import get_datetime_utc
from app.main import app
from app.modules.agents.models import Agent

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("redis_available")]
BASE = "/api/v1/agents"


@pytest.fixture
async def identity(client, superuser_token_headers):
    response = await client.post(
        BASE + "/", headers=superuser_token_headers, json={"name": "Workshop"}
    )
    assert response.status_code == 201
    agent_id = response.json()["id"]
    response = await client.post(
        f"{BASE}/{agent_id}/enrollment", headers=superuser_token_headers
    )
    registration = response.json()
    response = await client.post(
        BASE + "/enroll",
        json={
            "agent_id": agent_id,
            "enrollment_token": registration["enrollment_token"],
        },
    )
    assert response.status_code == 200
    credentials = response.json()
    response = await client.post(BASE + "/token", json=credentials)
    assert response.status_code == 200
    return agent_id, registration, credentials, response.json()["access_token"]


@asynccontextmanager
async def connection(token):
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": BASE + "/ws",
        "raw_path": (BASE + "/ws").encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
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


async def send(incoming, kind, **kwargs):
    await incoming.put(
        {
            "type": "websocket.receive",
            "text": json.dumps(
                {"version": 1, "id": str(uuid.uuid4()), "type": kind, **kwargs}
            ),
        }
    )


async def test_permissions_and_credential_isolation(
    client, identity, normal_user_token_headers, superuser_token_headers, db
):
    agent_id, registration, credentials, token = identity
    assert (await client.get(BASE + "/")).status_code == 401
    assert (
        await client.get(BASE + "/", headers=normal_user_token_headers)
    ).status_code == 403
    assert (
        await client.get(BASE + "/", headers={"Authorization": f"Bearer {token}"})
    ).status_code in (401, 403)
    assert (
        await client.post(
            BASE + "/enroll",
            json={
                "agent_id": agent_id,
                "enrollment_token": registration["enrollment_token"],
            },
        )
    ).status_code == 401
    assert (
        await client.post(
            BASE + "/token", json={**credentials, "agent_id": str(uuid.uuid4())}
        )
    ).status_code == 401
    public = (
        await client.get(f"{BASE}/{agent_id}", headers=superuser_token_headers)
    ).json()
    assert not any("hash" in key for key in public)
    stored = await db.get(Agent, uuid.UUID(agent_id))
    assert stored.credential_hash != credentials["credential"]
    assert stored.enrollment_hash is None


async def test_revision_and_assignment_validation(
    client, identity, superuser_token_headers
):
    agent_id, *_ = identity
    url = f"{BASE}/{agent_id}/config"
    body = {"revision": 1, "configuration": {"plugins": ["moonraker"]}}
    response = await client.put(url, headers=superuser_token_headers, json=body)
    assert response.status_code == 200
    assert response.json()["config_revision"] == 2
    assert (
        await client.put(url, headers=superuser_token_headers, json=body)
    ).status_code == 409
    body["configuration"]["devices"] = [
        {"id": str(uuid.uuid4()), "plugin": "unknown", "host": "printer", "port": 7125}
    ]
    assert (
        await client.put(url, headers=superuser_token_headers, json=body)
    ).status_code == 422


async def test_websocket_config_heartbeat_and_revocation(
    client, identity, superuser_token_headers
):
    agent_id, _, credentials, token = identity
    async with connection(token) as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        config = json.loads((await receive(outgoing))["text"])
        assert config["type"] == "config" and config["revision"] == 1
        await send(
            incoming,
            "hello",
            capabilities={"moonraker": ["status"]},
            payload={"agent_version": "1.2.3"},
        )
        assert json.loads((await receive(outgoing))["text"])["accepted"]
        await send(incoming, "config.applied", revision=1)
        assert json.loads((await receive(outgoing))["text"])["accepted"]
        public = (
            await client.get(f"{BASE}/{agent_id}", headers=superuser_token_headers)
        ).json()
        assert public["applied_revision"] == 1
        assert public["last_seen_at"]
        assert public["capabilities"] == {"moonraker": ["status"]}
        assert public["agent_version"] == "1.2.3"
        await client.put(
            f"{BASE}/{agent_id}/config",
            headers=superuser_token_headers,
            json={"revision": 1, "configuration": {"plugins": ["prusa"]}},
        )
        assert json.loads((await receive(outgoing))["text"])["revision"] == 2
        await send(incoming, "config.applied", revision=1)
        assert not json.loads((await receive(outgoing))["text"])["accepted"]
        await send(incoming, "config.rejected", revision=2)
        assert json.loads((await receive(outgoing))["text"])["accepted"]
        await client.patch(
            f"{BASE}/{agent_id}",
            headers=superuser_token_headers,
            json={"enabled": False},
        )
        assert (await receive(outgoing))["type"] == "websocket.close"
    assert (await client.post(BASE + "/token", json=credentials)).status_code == 401


async def test_websocket_user_token_denied(client, superuser_token_headers):  # noqa: ARG001
    async with connection(superuser_token_headers["Authorization"].split(" ")[1]) as (
        _,
        outgoing,
    ):
        assert (await receive(outgoing))["type"] == "websocket.close"


async def test_session_replacement_and_invalid_ack(identity):
    *_, token = identity
    async with connection(token) as (_, first):
        await receive(first)
        await receive(first)
        async with connection(token) as (incoming, second):
            assert (await receive(second))["type"] == "websocket.accept"
            await receive(second)
            assert (await receive(first))["type"] == "websocket.close"
            await send(incoming, "config.applied", revision=999)
            assert (await receive(second))["type"] == "websocket.close"


async def test_expiry_and_rotation(client, identity, superuser_token_headers, db):
    agent_id, _, credentials, token = identity
    await db.exec(
        update(Agent)
        .where(Agent.id == uuid.UUID(agent_id))
        .values(access_expires_at=get_datetime_utc() - timedelta(seconds=1))
    )
    await db.commit()
    async with connection(token) as (_, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.close"
    registration = (
        await client.post(
            f"{BASE}/{agent_id}/enrollment", headers=superuser_token_headers
        )
    ).json()
    assert (await client.post(BASE + "/token", json=credentials)).status_code == 401
    await db.exec(
        update(Agent)
        .where(Agent.id == uuid.UUID(agent_id))
        .values(enrollment_expires_at=get_datetime_utc() - timedelta(seconds=1))
    )
    await db.commit()
    assert (
        await client.post(
            BASE + "/enroll",
            json={
                "agent_id": agent_id,
                "enrollment_token": registration["enrollment_token"],
            },
        )
    ).status_code == 401


@pytest.mark.parametrize(
    "frame,code",
    [
        ({"type": "websocket.receive", "bytes": b"binary"}, 1003),
        ({"type": "websocket.receive", "text": "not-json"}, 1008),
        ({"type": "websocket.receive", "text": "x" * 65537}, 1009),
    ],
)
async def test_invalid_frames_close_cleanly(identity, frame, code, monkeypatch):
    from app.modules.agents.config import get_settings

    monkeypatch.setattr(get_settings(), "AGENT_MAX_MESSAGE_BYTES", 65536)
    *_, token = identity
    async with connection(token) as (incoming, outgoing):
        await receive(outgoing)
        await receive(outgoing)
        await incoming.put(frame)
        response = await receive(outgoing)
        assert response["type"] == "websocket.close"
        assert response["code"] == code


async def test_real_websocket_heartbeats_survive_sixty_seconds(
    client, identity, superuser_token_headers
):
    import socket

    import uvicorn
    from websockets.asyncio.client import connect

    agent_id, _, _, token = identity
    response = await client.put(
        f"{BASE}/{agent_id}/config",
        headers=superuser_token_headers,
        json={
            "revision": 1,
            "configuration": {
                "instances": [
                    {
                        "id": str(uuid.uuid4()),
                        "plugin": "moonraker",
                        "enabled": False,
                    }
                ]
            },
        },
    )
    assert response.status_code == 200
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error"))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(10):
            while not server.started:
                if task.done():
                    await task
                await asyncio.sleep(0.01)
        async with connect(
            f"ws://127.0.0.1:{listener.getsockname()[1]}{BASE}/ws",
            additional_headers={"Authorization": f"Bearer {token}"},
            proxy=None,
        ) as ws:
            config = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert config["configuration"]["instances"][0]["enabled"] is False
            for step in range(4):
                if step:
                    await asyncio.sleep(22)
                message = {"version": 1, "id": str(uuid.uuid4()), "type": "heartbeat"}
                await ws.send(json.dumps(message))
                ack = json.loads(await asyncio.wait_for(ws.recv(), 5))
                assert ack["type"] == "ack" and ack["accepted"] is True
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)
        listener.close()


async def test_session_refresh_preserves_token_and_connection(identity, db):
    agent_id, _, _, token = identity
    async with connection(token) as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await receive(outgoing)
        agent = await db.get(Agent, uuid.UUID(agent_id))
        session_id, access_hash = agent.session_id, agent.access_hash
        await db.exec(
            update(Agent)
            .where(Agent.id == uuid.UUID(agent_id))
            .values(access_expires_at=get_datetime_utc() + timedelta(seconds=60))
        )
        await db.commit()
        before = get_datetime_utc()
        await send(incoming, "session.refresh")
        assert json.loads((await receive(outgoing))["text"])["accepted"]
        await db.refresh(agent)
        assert agent.access_expires_at.replace(tzinfo=UTC) >= before + timedelta(
            minutes=14
        )
        assert agent.session_id == session_id
        assert agent.access_hash == access_hash
        await send(incoming, "heartbeat")
        assert json.loads((await receive(outgoing))["text"])["accepted"]


@pytest.mark.parametrize("invalid", ["expired", "disabled", "superseded"])
async def test_session_refresh_cannot_revive_invalid_session(identity, db, invalid):
    agent_id, _, _, token = identity
    async with connection(token) as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await receive(outgoing)
        changes = {
            "expired": {"access_expires_at": get_datetime_utc() - timedelta(seconds=1)},
            "disabled": {"enabled": False},
            "superseded": {"session_id": uuid.uuid4()},
        }[invalid]
        await db.exec(
            update(Agent).where(Agent.id == uuid.UUID(agent_id)).values(**changes)
        )
        await db.commit()
        await send(incoming, "session.refresh")
        response = await receive(outgoing)
        if response["type"] == "websocket.send":
            assert not json.loads(response["text"])["accepted"]
            response = await receive(outgoing)
        assert response["type"] == "websocket.close"
        assert response["code"] == 1008

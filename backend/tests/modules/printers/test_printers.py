import uuid

import pytest

from app.modules.printers.models import Printer

pytestmark = pytest.mark.anyio
BASE = "/api/v1/printers"


async def test_inventory_versioning_and_detection(client, superuser_token_headers, db):
    headers = superuser_token_headers
    body = {
        "name": " Workshop ",
        "provider": "moonraker",
        "provider_variant": "default",
        "provider_parms": {"url": "http://printer:7125", "api_key": "private-key"},
        "model": "Custom",
        "group": "Workshop",
    }
    created = await client.post(BASE + "/", headers=headers, json=body)
    assert created.status_code == 201
    printer = created.json()
    assert printer["name"] == "Workshop"
    assert printer["version"] == 1
    assert printer["detected_version"] is None
    assert "provider_parms" not in printer
    assert "private-key" not in created.text
    path = f"{BASE}/{printer['id']}"
    stored = await db.get(Printer, uuid.UUID(printer["id"]))
    stored.detected_model = "Detected model"
    stored.detected_version = "firmware-1"
    db.add(stored)
    await db.commit()
    update = {key: value for key, value in body.items() if key != "provider_parms"}
    update.update(version=1, name="Renamed")
    response = await client.put(path, headers=headers, json=update)
    assert response.status_code == 200
    assert response.json()["version"] == 2
    assert response.json()["detected_model"] == "Detected model"
    assert response.json()["detected_version"] == "firmware-1"
    await db.refresh(stored)
    assert stored.provider_parms == body["provider_parms"]
    assert (await client.put(path, headers=headers, json=update)).status_code == 409
    assert (await client.get(path, headers=headers)).json()["name"] == "Renamed"
    update.update(version=2, provider="prusalink")
    assert (await client.put(path, headers=headers, json=update)).status_code == 422
    update["provider_parms"] = {"url": "http://prusa", "api_key": "replacement"}
    assert (await client.put(path, headers=headers, json=update)).status_code == 200
    await db.refresh(stored)
    assert stored.provider_parms == update["provider_parms"]
    listing = await client.get(
        BASE + "/", headers=headers, params={"group": "Workshop", "limit": 1}
    )
    assert listing.json()["count"] == 1
    assert len(listing.json()["data"]) == 1
    assert "replacement" not in listing.text
    assert (
        await client.get(BASE + "/", headers=headers, params={"group": "Missing"})
    ).json()["count"] == 0
    assert (await client.get(BASE + "/", headers=headers, params={"skip": 1})).json()[
        "data"
    ] == []
    assert (await client.delete(path, headers=headers)).status_code == 200
    assert (await client.get(path, headers=headers)).status_code == 404
    assert (await client.put(path, headers=headers, json=update)).status_code == 404
    assert (await client.delete(path, headers=headers)).status_code == 404


async def test_access_and_validation(
    client, superuser_token_headers, normal_user_token_headers
):
    body = {"name": "Printer", "provider": "moonraker"}
    missing = f"{BASE}/{uuid.uuid4()}"
    for method, path, data in [
        ("GET", BASE + "/", None),
        ("POST", BASE + "/", body),
        ("GET", missing, None),
        ("PUT", missing, {**body, "version": 1}),
        ("DELETE", missing, None),
    ]:
        assert (await client.request(method, path, json=data)).status_code == 401
        assert (
            await client.request(
                method, path, json=data, headers=normal_user_token_headers
            )
        ).status_code == 403
    for changes in [
        {"name": " "},
        {"provider": "Bad Provider"},
        {"detected_name": "spoof"},
        {"version": 3},
        {"provider_parms": []},
    ]:
        assert (
            await client.post(
                BASE + "/", json={**body, **changes}, headers=superuser_token_headers
            )
        ).status_code == 422
    assert (
        await client.get(
            BASE + "/", params={"limit": 101}, headers=superuser_token_headers
        )
    ).status_code == 422
    created = (
        await client.post(BASE + "/", json=body, headers=superuser_token_headers)
    ).json()
    path = f"{BASE}/{created['id']}"
    for changes in [{}, {"version": 0}, {"version": 1, "detected_version": "spoof"}]:
        assert (
            await client.put(
                path, json={**body, **changes}, headers=superuser_token_headers
            )
        ).status_code == 422


async def test_agent_configuration_resolves_multiple_printers(
    client, superuser_token_headers, db
):
    from app.modules.agents.models import Agent
    from app.modules.agents.schemas import AgentConfiguration
    from app.modules.printers.agent_config import configuration

    headers = superuser_token_headers
    printers = []
    for name in ("First", "Second"):
        response = await client.post(
            BASE + "/",
            headers=headers,
            json={
                "name": name,
                "provider": "moonraker",
                "provider_parms": {
                    "url": f"http://{name.lower()}:7125",
                    "api_key": name + "-secret",
                },
            },
        )
        assert response.status_code == 201
        printers.append(response.json())
    agent = (
        await client.post("/api/v1/agents/", headers=headers, json={"name": "Workshop"})
    ).json()
    path = f"/api/v1/agents/{agent['id']}"
    instances = [
        {
            "id": str(uuid.uuid4()),
            "plugin": "moonraker",
            "config": {
                "printer_id": printer["id"],
                "report_interval": 30,
                "provider_parms": {"api_key": "must-not-persist"},
            },
            "allowed_actions": ["moonraker.info"],
        }
        for printer in printers
    ]
    result = await client.put(
        path + "/config",
        headers=headers,
        json={"revision": 1, "configuration": {"instances": instances}},
    )
    assert result.status_code == 200
    public = (await client.get(path, headers=headers)).json()
    assert public["config_revision"] == 2
    assert all(
        "provider_parms" not in instance["config"]
        for instance in public["configuration"]["instances"]
    )
    stored = await db.get(Agent, uuid.UUID(agent["id"]))
    resolved = await configuration(
        db, AgentConfiguration.model_validate(stored.configuration), resolved=True
    )
    assert len(resolved.instances) == 2
    for index, instance in enumerate(resolved.instances):
        assert (
            instance.config["provider_parms"]["api_key"]
            == printers[index]["name"] + "-secret"
        )
        assert instance.config["printer_version"] == 1
        assert instance.config["report_interval"] == 30
    await db.rollback()
    response = await client.put(
        f"{BASE}/{printers[0]['id']}",
        headers=headers,
        json={
            "version": 1,
            "name": "Renamed",
            "provider": "moonraker",
            "provider_parms": {"url": "http://new", "api_key": "new-secret"},
        },
    )
    assert response.status_code == 200
    public = (await client.get(path, headers=headers)).json()
    assert public["config_revision"] == 3
    assert public["configuration"]["instances"][0]["name"] == "Renamed"
    assert "new-secret" not in str(public)
    resolved = await configuration(
        db, AgentConfiguration.model_validate(public["configuration"]), resolved=True
    )
    assert resolved.instances[0].config["printer_version"] == 2
    assert resolved.instances[0].config["provider_parms"]["url"] == "http://new"
    await db.rollback()
    # Deleting one printer detaches only its instance and advances desired config.
    assert (
        await client.delete(f"{BASE}/{printers[0]['id']}", headers=headers)
    ).status_code == 200
    public = (await client.get(path, headers=headers)).json()
    assert public["config_revision"] == 4
    assert len(public["configuration"]["instances"]) == 1
    assert (
        public["configuration"]["instances"][0]["config"]["printer_id"]
        == printers[1]["id"]
    )
    # Missing references, duplicate printers and wrong drivers cannot be saved.
    valid = public["configuration"]["instances"][0]
    for invalid in [
        [{**valid, "config": {"printer_id": str(uuid.uuid4())}}],
        [{**valid, "plugin": "prusalink"}],
        [valid, {**valid, "id": str(uuid.uuid4())}],
    ]:
        result = await client.put(
            path + "/config",
            headers=headers,
            json={"revision": 4, "configuration": {"instances": invalid}},
        )
        assert result.status_code == 422
    assert (await client.get(path, headers=headers)).json()["config_revision"] == 4


async def test_detection_is_bound_to_current_assignment_and_does_not_redistribute(db):
    from datetime import timedelta
    from unittest.mock import AsyncMock

    from app.core.datetime import get_datetime_utc
    from app.modules.agents.models import Agent
    from app.modules.agents.schemas import AgentConfiguration, AgentMessage
    from app.modules.agents.service import accept_data

    printer = Printer(name="Manual name", model="Manual model", provider="moonraker")
    other = Printer(name="Other", provider="moonraker")
    db.add_all([printer, other])
    await db.flush()
    instance_id = uuid.uuid4()
    agent = Agent(
        name="Workshop",
        config_revision=2,
        applied_revision=2,
        configuration=AgentConfiguration.model_validate(
            {
                "instances": [
                    {
                        "id": str(instance_id),
                        "plugin": "moonraker",
                        "config": {"printer_id": str(printer.id)},
                    }
                ]
            }
        ).model_dump(mode="json"),
    )
    db.add(agent)
    await db.commit()
    store = AsyncMock()
    store.receive.return_value = True
    now = get_datetime_utc() - timedelta(seconds=1)
    payload = {
        "printer_id": str(printer.id),
        "printer_version": 1,
        "observed_at": now.isoformat(),
        "detected_name": "Klipper host",
        "detected_version": "v0.12",
    }

    async def send(data=None, device_id=instance_id):
        message = AgentMessage(
            version=1,
            id=uuid.uuid4(),
            type="event",
            topic="moonraker.info",
            device_id=device_id,
            payload=payload if data is None else data,
        )
        return await accept_data(db, agent, message, store, uuid.uuid4())

    assert await send()
    await db.commit()
    await db.refresh(printer)
    await db.refresh(agent)
    assert (printer.name, printer.model, printer.version) == (
        "Manual name",
        "Manual model",
        1,
    )
    assert (printer.detected_name, printer.detected_version) == (
        "Klipper host",
        "v0.12",
    )
    assert agent.config_revision == 2
    # SQLite reloads detected_at without tzinfo; a newer report must still update.
    assert await send(
        {**payload, "observed_at": (now + timedelta(microseconds=1)).isoformat()}
    )
    await db.commit()
    await db.refresh(printer)
    assert printer.detected_at.replace(tzinfo=now.tzinfo) == now + timedelta(
        microseconds=1
    )
    assert not await send(device_id=uuid.uuid4())
    assert not await send({**payload, "printer_id": str(other.id)})
    assert not await send({**payload, "printer_version": 2})
    assert not await send({**payload, "name": "Overwrite"})
    assert await send(
        {
            **payload,
            "observed_at": (now - timedelta(seconds=1)).isoformat(),
            "detected_name": "Old",
        }
    )
    await db.refresh(printer)
    assert printer.detected_name == "Klipper host"
    agent.config_revision = 3
    await db.commit()
    assert not await send()


async def test_socket_delivers_resolved_configuration(client, db):  # noqa: ARG001
    from datetime import timedelta
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.core.datetime import get_datetime_utc
    from app.main import app
    from app.modules.agents.models import Agent
    from app.modules.agents.router import connection
    from app.modules.agents.schemas import AgentConfiguration
    from app.modules.agents.service import digest

    printer = Printer(
        name="Printer",
        provider="moonraker",
        provider_parms={"url": "http://printer:7125", "api_key": "secret"},
    )
    db.add(printer)
    await db.flush()
    secret = "x" * 48
    agent = Agent(
        name="Workshop",
        access_hash=digest(secret),
        access_expires_at=get_datetime_utc() + timedelta(minutes=5),
        configuration=AgentConfiguration.model_validate(
            {
                "instances": [
                    {
                        "id": str(uuid.uuid4()),
                        "plugin": "moonraker",
                        "config": {"printer_id": str(printer.id)},
                    }
                ]
            }
        ).model_dump(mode="json"),
    )
    db.add(agent)
    await db.commit()
    socket = SimpleNamespace(
        app=app,
        headers={"authorization": f"Bearer {agent.id}.{secret}"},
        accept=AsyncMock(),
        close=AsyncMock(),
        send_json=AsyncMock(),
        receive=AsyncMock(return_value={"type": "websocket.disconnect"}),
    )
    store = AsyncMock()
    await connection(socket, store)
    socket.accept.assert_awaited_once()
    sent = socket.send_json.await_args.args[0]
    assert sent["type"] == "config"
    assert sent["revision"] == 1
    instance = sent["configuration"]["instances"][0]
    assert instance["config"]["provider_parms"] == printer.provider_parms
    assert instance["config"]["printer_version"] == 1
    assert instance["name"] == "Printer"


async def test_edit_settings_preserves_and_clears_credentials(
    client, superuser_token_headers, db
):
    headers = superuser_token_headers
    response = await client.post(
        BASE + "/",
        headers=headers,
        json={
            "name": "Editable",
            "provider": "moonraker",
            "provider_parms": {
                "url": "http://printer:7125",
                "api_key": "hidden",
                "custom_secret": "hidden-too",
                "websocket": {"ping_interval": 45, "logging": {"receive": True}},
            },
        },
    )
    assert response.status_code == 201
    public = response.json()
    assert public["provider_settings"]["url"] == "http://printer:7125"
    assert "hidden" not in response.text
    path = f"{BASE}/{public['id']}"
    body = {
        "name": "Editable",
        "provider": "moonraker",
        "version": 1,
        "merge_provider_parms": True,
        "provider_parms": {"websocket": {"logging": {"receive": False}}},
    }
    assert (await client.put(path, headers=headers, json=body)).status_code == 200
    stored = await db.get(Printer, uuid.UUID(public["id"]))
    await db.refresh(stored)
    assert stored.provider_parms["api_key"] == "hidden"
    assert stored.provider_parms["websocket"]["ping_interval"] == 45
    assert stored.provider_parms["websocket"]["logging"]["receive"] is False
    body.update(version=2, provider_parms={"api_key": None})
    assert (await client.put(path, headers=headers, json=body)).status_code == 200
    await db.refresh(stored)
    assert stored.provider_parms["api_key"] is None

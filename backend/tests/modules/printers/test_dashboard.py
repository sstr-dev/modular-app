import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest
from redis.exceptions import ConnectionError

from app.core.datetime import get_datetime_utc
from app.modules.agents.models import Agent
from app.modules.printers.dashboard import overview as dashboard
from app.modules.printers.models import Printer

pytestmark = pytest.mark.anyio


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


async def test_user_dashboard_isolated_and_read_only(
    client, normal_user_token_headers, db, monkeypatch
):
    now = get_datetime_utc()
    first = Printer(
        name="Alpha",
        provider="moonraker",
        group="Lab",
        provider_parms={"url": "http://private", "api_key": "secret"},
        notes="private notes",
    )
    second = Printer(name="Beta", provider="moonraker")
    db.add_all([first, second])
    await db.commit()
    instances = [uuid.uuid4(), uuid.uuid4()]
    agent = Agent(
        name="Worker",
        applied_revision=1,
        session_id=uuid.uuid4(),
        configuration={
            "instances": [
                {
                    "id": str(instance),
                    "plugin": "moonraker",
                    "config": {"printer_id": str(printer.id)},
                }
                for instance, printer in zip(instances, [first, second], strict=True)
            ]
        },
    )
    db.add(agent)
    await db.commit()

    def row(index, state, age=0):
        printer = [first, second][index]
        at = (now - timedelta(seconds=age)).isoformat()
        return {
            "type": "event",
            "topic": "moonraker.status",
            "device_id": str(instances[index]),
            "created_at": at,
            "payload": {
                "printer_id": str(printer.id),
                "printer_version": 1,
                "observed_at": at,
                "status": {
                    "print_stats": {
                        "state": state,
                        "filename": "part.gcode",
                        "print_duration": 60,
                    },
                    "virtual_sdcard": {"progress": 0.25},
                    "extruder": {"temperature": 200, "target": 210},
                },
            },
        }

    rows = [row(0, "printing"), row(1, "paused", 100)]
    spoof = row(0, "error")
    spoof["payload"]["printer_id"] = str(second.id)
    rows.insert(0, spoof)

    class Store:
        settings = SimpleNamespace(AGENT_COMMS_LIMIT=200)

        async def presence(self, ids):
            return [
                {"at": now.isoformat(), "session_id": str(agent.session_id)}
                for _ in ids
            ]

        async def messages(self, *args):
            return rows

    @asynccontextmanager
    async def store():
        yield Store()

    monkeypatch.setattr(dashboard, "communication_store", store)
    assert (await client.get("/api/v1/printer-dashboard/")).status_code == 401
    response = await client.get(
        "/api/v1/printer-dashboard/", headers=normal_user_token_headers
    )
    assert response.status_code == 200
    a, b = response.json()["data"]
    assert a["state"] == "printing" and a["connection"] == "online"
    assert a["progress"] == 0.25
    assert a["temperatures"][0]["current"] == 200
    assert b["state"] == "paused" and b["connection"] == "stale"
    for secret in (
        "secret",
        "http://private",
        "private notes",
        "provider_parms",
        "configuration",
    ):
        assert secret not in response.text
    assert (
        await client.get("/api/v1/printers/", headers=normal_user_token_headers)
    ).status_code == 403
    filtered = await client.get(
        "/api/v1/printer-dashboard/?group=Lab", headers=normal_user_token_headers
    )
    assert filtered.json()["count"] == 1
    assert len(filtered.json()["data"]) == 1
    rows[1]["payload"]["printer_version"] = 2
    response = await client.get(
        "/api/v1/printer-dashboard/", headers=normal_user_token_headers
    )
    assert response.json()["data"][0]["state"] == "unknown"


async def test_dashboard_survives_store_outage(
    client, normal_user_token_headers, db, monkeypatch
):
    db.add(Printer(name="Offline", provider="moonraker"))
    await db.commit()

    @asynccontextmanager
    async def unavailable():
        raise ConnectionError("unavailable")
        yield

    monkeypatch.setattr(dashboard, "communication_store", unavailable)
    response = await client.get(
        "/api/v1/printer-dashboard/", headers=normal_user_token_headers
    )
    assert response.status_code == 200
    assert response.json()["live_available"] is False
    assert response.json()["data"][0]["connection"] == "unknown"


async def test_snapshot_disconnect_and_invalid_values():
    now = get_datetime_utc()
    view = dashboard.PrinterOverview(
        id=uuid.uuid4(),
        name="Test",
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    dashboard.apply_snapshot(
        view,
        {
            "topic": "moonraker.status",
            "payload": {
                "observed_at": (now - timedelta(seconds=2)).isoformat(),
                "status": {
                    "print_stats": {"state": "printing"},
                    "virtual_sdcard": {"progress": 4},
                    "extruder": {"temperature": float("nan")},
                },
            },
        },
        True,
        now,
    )
    assert view.progress == 1
    assert view.temperatures[0].current is None
    dashboard.apply_snapshot(
        view,
        {
            "topic": "moonraker.connection",
            "payload": {"observed_at": now.isoformat(), "state": "offline"},
        },
        True,
        now,
    )
    assert view.connection == "offline" and view.state == "printing"


async def test_dashboard_permissions(
    client, normal_user_token_headers, superuser_token_headers, db
):
    from sqlalchemy import delete
    from sqlmodel import select

    from app.modules.rbac.models import Permission, UserPermission

    db.add(
        Printer(
            name="Restricted",
            provider="moonraker",
            detected_name="device-name",
            detected_version="firmware",
        )
    )
    await db.commit()
    url = "/api/v1/printer-dashboard/"
    response = await client.get(url, headers=normal_user_token_headers)
    assert response.json()["data"][0]["detected_version"] == "firmware"
    details = (
        await db.exec(select(Permission).where(Permission.key == "printers:details"))
    ).one()
    await db.exec(
        delete(UserPermission).where(UserPermission.permission_id == details.id)
    )
    await db.commit()
    response = await client.get(url, headers=normal_user_token_headers)
    assert response.status_code == 200
    assert response.json()["data"][0]["detected_version"] is None
    assert "device-name" not in response.text
    await db.exec(delete(UserPermission))
    await db.commit()
    assert (await client.get(url, headers=normal_user_token_headers)).status_code == 403
    assert (await client.get(url, headers=superuser_token_headers)).status_code == 200

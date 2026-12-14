import logging
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from agent.modules import builtin_modules
from agent.modules.moonraker import MoonrakerModule
from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus
from app.core.exceptions import DomainError
from app.modules.maintenance.models import MaintenanceTask
from app.modules.printers import control
from app.modules.printers.history.tracking import PrintTracker, record_state
from app.modules.printers.models import (
    Printer,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.printers.wire import PrinterState
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio
BASE = "/api/v1/printer-dashboard"


def report(printer: Printer, state: str, at, **values) -> PrinterState:
    return PrinterState(
        printer_id=str(printer.id),
        printer_version=printer.version,
        observed_at=at.isoformat(),
        state=state,
        **values,
    )


async def grant(db: AsyncSession, *keys: str) -> None:
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in keys:
        permission = (
            await db.exec(select(Permission).where(Permission.key == key))
        ).first()
        if permission is None:
            permission = Permission(key=key, category="printers")
            db.add(permission)
            await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


async def apply(db, state):
    printer, transitions = await record_state(db, state)
    await db.commit()
    return [name for name, _ in transitions]


async def test_print_lifecycle_is_recorded_and_throttled(db):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    now = get_datetime_utc()
    started = report(
        printer, "printing", now, filename="a.gcode", progress=0.1, print_duration=60
    )
    assert await apply(db, started) == ["printers.print_started"]
    job = (await db.exec(select(PrintJob))).one()
    assert job.state == "printing"
    assert job.started_at.replace(tzinfo=None) == (now - timedelta(seconds=60)).replace(
        tzinfo=None
    )
    # Duplicate/out-of-order reports are ignored, progress-only writes throttled.
    assert await apply(db, started) == []
    quick = report(
        printer,
        "printing",
        now + timedelta(seconds=5),
        filename="a.gcode",
        progress=0.2,
    )
    assert await apply(db, quick) == []
    await db.refresh(job)
    assert job.progress == 0.1
    later = report(
        printer,
        "printing",
        now + timedelta(seconds=40),
        filename="a.gcode",
        progress=0.5,
    )
    assert await apply(db, later) == []
    await db.refresh(job)
    assert job.progress == 0.5
    assert await apply(
        db, report(printer, "paused", now + timedelta(seconds=41), filename="a.gcode")
    ) == ["printers.print_paused"]
    assert await apply(
        db, report(printer, "printing", now + timedelta(seconds=42), filename="a.gcode")
    ) == ["printers.print_resumed"]
    assert await apply(
        db,
        report(
            printer,
            "completed",
            now + timedelta(seconds=50),
            filename="a.gcode",
            progress=1,
            filament_used_mm=1500,
        ),
    ) == ["printers.print_completed"]
    await db.refresh(job)
    assert job.state == "completed" and job.finished_at is not None
    assert job.filament_used_mm == 1500
    # A persisting terminal state does not create or close anything else.
    assert (
        await apply(db, report(printer, "completed", now + timedelta(seconds=60))) == []
    )
    # File change interrupts the open print; standby closes it as interrupted.
    t = now + timedelta(seconds=70)
    await apply(db, report(printer, "printing", t, filename="b.gcode"))
    assert await apply(
        db, report(printer, "printing", t + timedelta(seconds=1), filename="c.gcode")
    ) == ["printers.print_failed", "printers.print_started"]
    assert await apply(db, report(printer, "idle", t + timedelta(seconds=2))) == [
        "printers.print_failed"
    ]
    await apply(db, report(printer, "printing", t + timedelta(seconds=3), filename="d"))
    assert await apply(
        db, report(printer, "error", t + timedelta(seconds=4), message="Heater")
    ) == ["printers.print_failed"]
    states = {
        job.filename: job.state for job in (await db.exec(select(PrintJob))).all()
    }
    assert states == {
        "a.gcode": "completed",
        "b.gcode": "interrupted",
        "c.gcode": "interrupted",
        "d": "failed",
    }
    # Reports for an outdated printer version are ignored.
    printer.version = 2
    db.add(printer)
    await db.commit()
    stale = report(printer, "printing", t + timedelta(seconds=9), filename="x")
    stale = stale.model_copy(update={"printer_version": 1})
    assert await apply(db, stale) == []


async def test_tracker_emits_print_events(db_engine, db):
    printer = Printer(name="Alpha", provider="moonraker", group="Lab")
    db.add(printer)
    await db.commit()
    bus = EventBus()
    domain_events.register_events(bus)
    received = []
    bus.subscribe(
        "printers.print_started",
        lambda event, data, caller: received.append((event, data, caller)),
    )
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    tracker = PrintTracker(bus, sessions)
    state = report(printer, "printing", get_datetime_utc(), filename="part.gcode")
    data = domain_events.AgentDataReceived(
        agent_id=uuid.uuid4(),
        agent_type="printer",
        message_id=uuid.uuid4(),
        message_type="event",
        topic="moonraker.status",
        payload=state.model_dump(mode="json"),
    )
    await bus.emit("agents.data_received", data, caller="agents")
    tracker.close()
    await bus.emit("agents.data_received", data, caller="agents")
    assert len(received) == 1
    event, payload, caller = received[0]
    assert caller == "printers"
    assert payload.printer_name == "Alpha" and payload.group == "Lab"
    assert payload.filename == "part.gcode" and payload.state == "printing"


async def test_operations_log_and_history_api(
    client, superuser_token_headers, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    path = f"{BASE}/{printer.id}"
    user = normal_user_token_headers
    # Reading needs read+details, actions need operate.
    assert (await client.get(path + "/log", headers=user)).status_code == 403
    await grant(db, "printers:read", "printers:details")
    assert (await client.get(path + "/log", headers=user)).json()["count"] == 0
    assert (
        await client.post(path + "/operations/hold", headers=user)
    ).status_code == 403
    await grant(db, "printers:operate")

    held = await client.post(
        path + "/operations/hold", headers=user, json={"note": "Check bed"}
    )
    assert held.status_code == 200
    assert held.json()["is_held"] is True and held.json()["version"] == 1
    assert (
        await client.post(path + "/operations/hold", headers=user)
    ).status_code == 409
    assert (await client.post(path + "/operations/release", headers=user)).json()[
        "is_held"
    ] is False
    retired = await client.post(
        path + "/operations/decommission", headers=user, json={"note": "Nozzle"}
    )
    assert retired.json()["is_active"] is False
    assert retired.json()["decommission_note"] == "Nozzle"
    assert (
        await client.post(path + "/operations/hold", headers=user)
    ).status_code == 409
    assert (
        await client.post(path + "/operations/unknown", headers=user)
    ).status_code == 422

    # Decommissioned printers are hidden from the dashboard unless requested.
    assert (await client.get(BASE + "/", headers=user)).json()["count"] == 0
    shown = await client.get(
        BASE + "/", headers=user, params={"include_inactive": True}
    )
    assert shown.json()["data"][0]["is_active"] is False
    restored = await client.post(path + "/operations/recommission", headers=user)
    assert restored.json()["is_active"] is True
    assert restored.json()["decommissioned_at"] is None

    assert (
        await client.post(path + "/log", headers=user, json={"note": "  "})
    ).status_code == 422
    note = await client.post(
        path + "/log", headers=user, json={"note": "Belt tensioned"}
    )
    assert note.status_code == 201 and note.json()["kind"] == "note"
    log = (await client.get(path + "/log", headers=user)).json()
    assert log["count"] == 5
    assert [entry["kind"] for entry in log["data"]][0] == "note"
    assert {entry["actor"] for entry in log["data"]} == {"test@example.com"}
    assert [entry["kind"] for entry in log["data"]][1:] == [
        "recommission",
        "decommission",
        "release",
        "hold",
    ]

    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="part.gcode",
            state="completed",
            started_at=get_datetime_utc(),
            last_observed_at=get_datetime_utc(),
        )
    )
    await db.commit()
    jobs = (await client.get(path + "/jobs", headers=user)).json()
    assert jobs["count"] == 1 and jobs["data"][0]["filename"] == "part.gcode"
    missing = f"{BASE}/{uuid.uuid4()}"
    assert (await client.get(missing + "/jobs", headers=user)).status_code == 404

    # Without an agent assignment, control is refused before anything is queued.
    response = await client.post(
        path + "/control/pause", headers=superuser_token_headers
    )
    assert response.status_code == 409
    assert "printer control" in response.json()["detail"].lower()
    assert (
        await client.post(path + "/control/explode", headers=superuser_token_headers)
    ).status_code == 422
    # Deleting the printer removes its history and log.
    assert (
        await client.delete(
            f"/api/v1/printers/{printer.id}", headers=superuser_token_headers
        )
    ).status_code == 200
    assert (await db.exec(select(PrinterLogEntry))).all() == []
    assert (await db.exec(select(PrintJob))).all() == []


async def test_send_control_records_command(db, db_engine, monkeypatch):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    calls = []

    async def run_command(_factory, _printer_id, topic, payload, purpose, *_, **__):
        calls.append((topic, payload, purpose))
        return {"accepted": True}, ()

    monkeypatch.setattr(control, "run_command", run_command)
    await control.send_control(sessions, printer.id, "cancel", "op@example.com")
    assert calls == [("cancel", {}, "printer control")]
    entry = (await db.exec(select(PrinterLogEntry))).one()
    assert (entry.kind, entry.note, entry.actor) == (
        "command",
        "cancel",
        "op@example.com",
    )
    with pytest.raises(DomainError, match="Unsupported"):
        await control.send_control(sessions, printer.id, "explode", None)


async def test_moonraker_control_actions():
    actions = builtin_modules()["moonraker"].actions
    assert {"moonraker.pause", "moonraker.resume", "moonraker.cancel"} <= actions
    printer_id = uuid.uuid4()
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("control-test")),
        {
            "printer_id": str(printer_id),
            "printer_version": 1,
            "provider_parms": {"url": "http://printer"},
        },
    )
    # Without a WebSocket, actions use the equivalent REST endpoint.
    module._rest = AsyncMock(return_value="ok")
    await module.execute("moonraker.pause", {})
    module._rest.assert_awaited_once_with("POST", "/printer/print/pause", None)
    module.websocket.socket = object()
    module.websocket.request = AsyncMock(return_value="ok")
    result = await module.execute("moonraker.resume", {})
    module.websocket.request.assert_awaited_once_with("printer.print.resume")
    assert result == {
        "printer_id": str(printer_id),
        "action": "resume",
        "accepted": True,
    }
    with pytest.raises(ValueError):
        await module.execute("moonraker.cancel", {"force": True})


async def test_fleet_summary(client, normal_user_token_headers, db, monkeypatch):
    from app.modules.printers.dashboard import fleet
    from app.modules.printers.dashboard.overview import Dashboard, PrinterOverview

    await grant(db, "printers:read")
    now = get_datetime_utc()
    busy = Printer(name="Busy", provider="moonraker", group="Lab")
    held = Printer(name="Held", provider="moonraker", group="Lab", is_held=True)
    broken = Printer(name="Broken", provider="moonraker", group="Lab")
    retired = Printer(
        name="Retired", provider="moonraker", group="Lab", is_active=False
    )
    db.add_all([busy, held, broken, retired])
    await db.commit()
    db.add_all(
        [
            PrintJob(
                printer_id=busy.id,
                filename="ok",
                state="completed",
                print_duration=3600,
                filament_used_mm=2000,
                started_at=now - timedelta(hours=3),
                finished_at=now - timedelta(hours=2),
                last_observed_at=now,
            ),
            PrintJob(
                printer_id=held.id,
                filename="bad",
                state="interrupted",
                print_duration=1800,
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=1, minutes=30),
                last_observed_at=now,
            ),
            PrintJob(
                printer_id=busy.id,
                filename="old",
                state="completed",
                started_at=now - timedelta(days=3),
                finished_at=now - timedelta(days=3),
                last_observed_at=now,
            ),
        ]
    )
    await db.commit()

    async def fake_overview(*args):
        include_inactive = args[-1]
        assert include_inactive is False
        views = [
            PrinterOverview(
                id=busy.id,
                name="Busy",
                group="Lab",
                model=None,
                detected_model=None,
                detected_name=None,
                detected_version=None,
                connection="online",
                state="printing",
                filename="part.gcode",
                progress=0.5,
                print_duration=600,
                estimated_duration=1200,
            ),
            PrinterOverview(
                id=held.id,
                name="Held",
                group="Lab",
                model=None,
                detected_model=None,
                detected_name=None,
                detected_version=None,
                is_held=True,
                connection="online",
                state="idle",
            ),
            PrinterOverview(
                id=broken.id,
                name="Broken",
                group="Lab",
                model=None,
                detected_model=None,
                detected_name=None,
                detected_version=None,
                connection="online",
                state="error",
            ),
        ]
        return Dashboard(data=views, count=3)

    # Due maintenance puts an otherwise fine printer on the attention list.
    db.add(
        MaintenanceTask(
            printer_id=busy.id,
            name="Clean nozzle",
            interval_days=1,
            last_done_at=now - timedelta(days=2),
        )
    )
    await db.commit()
    monkeypatch.setattr(fleet, "overview", fake_overview)
    response = await client.get(
        BASE + "/summary", headers=normal_user_token_headers, params={"group": "Lab"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["active"] == 3 and body["decommissioned"] == 1 and body["held"] == 1
    assert body["states"]["printing"] == 1 and body["states"]["error"] == 1
    assert body["states"]["idle"] == 1
    assert [item["reason"] for item in body["attention"]] == [
        "error",
        "held",
        "maintenance",
    ]
    assert body["finishing_soon"][0]["name"] == "Busy"
    assert body["finishing_soon"][0]["remaining_seconds"] == 600
    stats = body["stats"]
    assert (stats["completed"], stats["failed"], stats["cancelled"]) == (1, 1, 0)
    assert stats["success_rate"] == 0.5
    assert stats["print_hours"] == 1.5 and stats["filament_m"] == 2
    # 1.5 busy hours over 3 printers x 24 hours.
    assert abs(stats["utilization"] - 1.5 / 72) < 1e-6


async def test_filament_library_and_loaded_material(
    client, superuser_token_headers, normal_user_token_headers, db
):
    admin, user = superuser_token_headers, normal_user_token_headers
    await grant(db, "printers:read", "printers:operate")
    assert (
        await client.post("/api/v1/filaments/types", headers=user, json={"name": "PLA"})
    ).status_code == 403
    pla = await client.post(
        "/api/v1/filaments/types", headers=admin, json={"name": " PLA "}
    )
    assert pla.status_code == 201 and pla.json()["name"] == "PLA"
    assert (
        await client.post(
            "/api/v1/filaments/types", headers=admin, json={"name": "PLA"}
        )
    ).status_code == 409
    red = await client.post(
        "/api/v1/filaments/colors",
        headers=admin,
        json={"type_id": pla.json()["id"], "name": "Red", "hex_color": "#ff0000"},
    )
    assert red.status_code == 201 and red.json()["hex_color"] == "#FF0000"
    assert (
        await client.post(
            "/api/v1/filaments/colors",
            headers=admin,
            json={"type_id": pla.json()["id"], "name": "Blue", "hex_color": "blue"},
        )
    ).status_code == 422
    library = (await client.get("/api/v1/filaments/", headers=user)).json()
    assert [t["name"] for t in library["types"]] == ["PLA"]
    assert [c["name"] for c in library["colors"]] == ["Red"]

    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    path = f"{BASE}/{printer.id}/material"
    assert (
        await client.put(path, headers=user, json={"material": "ABS"})
    ).status_code == 422
    assert (
        await client.put(path, headers=user, json={"material": "PLA", "color": "Blue"})
    ).status_code == 422
    assert (
        await client.put(path, headers=user, json={"color": "Red"})
    ).status_code == 422
    loaded = await client.put(
        path, headers=user, json={"material": "PLA", "color": "Red"}
    )
    assert loaded.status_code == 200
    assert (loaded.json()["loaded_material"], loaded.json()["loaded_color"]) == (
        "PLA",
        "Red",
    )
    assert loaded.json()["version"] == 1
    log = (
        await client.get(f"{BASE}/{printer.id}/log", headers=superuser_token_headers)
    ).json()
    assert log["data"][0]["kind"] == "material" and log["data"][0]["note"] == "PLA Red"
    # Deleting a type removes its colors but keeps the printer's stored names.
    assert (
        await client.delete(
            f"/api/v1/filaments/types/{pla.json()['id']}", headers=admin
        )
    ).status_code == 200
    assert (await client.get("/api/v1/filaments/", headers=user)).json() == {
        "types": [],
        "colors": [],
    }
    await db.refresh(printer)
    assert printer.loaded_material == "PLA"
    cleared = await client.put(path, headers=user, json={})
    assert cleared.json()["loaded_material"] is None


def test_unsupported_actions_are_rejected_before_reaching_the_agent():
    from app.modules.agents.models import Agent
    from app.modules.agents.schemas import AgentConfiguration
    from app.modules.agents.service import unsupported_actions

    configuration = AgentConfiguration.model_validate(
        {
            "instances": [
                {
                    "id": str(uuid.uuid4()),
                    "plugin": "moonraker",
                    "config": {"printer_id": str(uuid.uuid4())},
                    "allowed_actions": ["moonraker.history", "moonraker.pause"],
                }
            ]
        }
    )
    old = Agent(name="old", capabilities={"moonraker": ["moonraker.history"]})
    new = Agent(
        name="new",
        capabilities={"moonraker": ["moonraker.history", "moonraker.pause"]},
    )
    assert unsupported_actions(old, configuration) == ["moonraker.pause"]
    assert unsupported_actions(new, configuration) == []
    # Unknown before the first connection.
    assert unsupported_actions(Agent(name="fresh"), configuration) == []

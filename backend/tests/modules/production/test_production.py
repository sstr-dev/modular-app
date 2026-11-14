import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.printers.files import service as print_files
from app.modules.printers.models import Printer, PrintFile, PrintJob
from app.modules.production import service
from app.modules.production.models import Dispatch, Part, Project
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio
BASE = "/api/v1/production"


async def grant(db, *keys):
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in keys:
        permission = Permission(key=key, category="printers")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


@pytest.fixture
def sent(monkeypatch):
    calls = []

    async def send_file(_factory, printer_id, file_id, start, url, actor):
        calls.append((printer_id, file_id, start, url, actor))

    monkeypatch.setattr(print_files, "send_file", send_file)
    return calls


async def print_event(db, name, printer, filename, job_id, state="printing"):
    await db.refresh(printer)
    data = domain_events.PrintEvent(
        printer_id=printer.id,
        printer_name=printer.name,
        job_id=job_id,
        filename=filename,
        state=state,
    )
    await service.on_print_event(db, name, data)
    db.expire_all()


async def test_project_part_dispatch_confirm_flow(
    client, normal_user_token_headers, db, sent
):
    headers = normal_user_token_headers
    k1c = Printer(name="K1C-1", provider="moonraker", model="K1C", group="Farm")
    mk4 = Printer(name="MK4-1", provider="moonraker", model="MK4S")
    k1c_file = PrintFile(
        filename="4x Clip.gcode",
        size=1,
        sha256="a" * 64,
        printer_model="K1C",
        parts_per_plate=4,
    )
    db.add_all([k1c, mk4, k1c_file])
    await db.commit()
    k1c_id, mk4_id, file_id = k1c.id, mk4.id, k1c_file.id

    await grant(db, "printers:read")
    body = {"name": "Clips", "status": "active", "printer_group": "Farm"}
    assert (
        await client.post(BASE + "/projects", headers=headers, json=body)
    ).status_code == 403
    await grant(db, "printers:operate")
    project = (await client.post(BASE + "/projects", headers=headers, json=body)).json()
    assert project["status"] == "active" and project["parts"] == []
    detail = await client.post(
        f"{BASE}/projects/{project['id']}/parts",
        headers=headers,
        json={"name": "Clip", "target_qty": 6, "file_ids": [str(file_id)]},
    )
    assert detail.status_code == 201
    part = detail.json()["parts"][0]
    assert part["remaining_qty"] == 6 and part["files"][0]["printer_model"] == "K1C"

    # No file fits the MK4S.
    wrong = await client.post(
        f"{BASE}/parts/{part['id']}/dispatch",
        headers=headers,
        json={"printer_id": str(mk4_id)},
    )
    assert wrong.status_code == 422
    first = await client.post(
        f"{BASE}/parts/{part['id']}/dispatch",
        headers=headers,
        json={"printer_id": str(k1c_id)},
    )
    assert first.status_code == 200, first.text
    dispatch = first.json()
    assert dispatch["status"] == "sending" and dispatch["parts_per_plate"] == 4
    assert (
        sent[0][0] == k1c_id
        and sent[0][2] is True
        and sent[0][3].startswith("http://test")
    )
    # One production print per printer at a time.
    again = await client.post(
        f"{BASE}/parts/{part['id']}/dispatch",
        headers=headers,
        json={"printer_id": str(k1c_id)},
    )
    assert again.status_code == 409
    detail = (
        await client.get(f"{BASE}/projects/{project['id']}", headers=headers)
    ).json()
    assert detail["parts"][0]["in_progress_qty"] == 4
    assert detail["parts"][0]["remaining_qty"] == 2

    # Print lifecycle from tracker events.
    job = PrintJob(
        printer_id=k1c_id,
        filename="4x Clip.gcode",
        state="printing",
        started_at=get_datetime_utc(),
        last_observed_at=get_datetime_utc(),
    )
    db.add(job)
    await db.commit()
    job_id = job.id
    await print_event(db, "printers.print_started", k1c, "other.gcode", job_id)
    assert (await db.get(Dispatch, uuid.UUID(dispatch["id"]))).status == "sending"
    await print_event(db, "printers.print_started", k1c, "4x Clip.gcode", job_id)
    assert (await db.get(Dispatch, uuid.UUID(dispatch["id"]))).status == "printing"
    await print_event(
        db, "printers.print_completed", k1c, "4x Clip.gcode", job_id, "completed"
    )
    stored = await db.get(Dispatch, uuid.UUID(dispatch["id"]))
    assert stored.status == "awaiting_confirmation"
    assert (await db.get(Printer, k1c_id)).is_held is True

    confirmed = await client.post(
        f"{BASE}/dispatches/{dispatch['id']}/confirm",
        headers=headers,
        json={"good_qty": 3},
    )
    assert confirmed.status_code == 200 and confirmed.json()["good_qty"] == 3
    db.expire_all()
    assert (await db.get(Printer, k1c_id)).is_held is False
    assert (await db.get(Part, uuid.UUID(part["id"]))).completed_qty == 3
    assert (
        await client.post(
            f"{BASE}/dispatches/{dispatch['id']}/confirm",
            headers=headers,
            json={"good_qty": 3},
        )
    ).status_code == 409

    # Second plate: credit reaches the target and completes the project.
    second = (
        await client.post(
            f"{BASE}/parts/{part['id']}/dispatch",
            headers=headers,
            json={"printer_id": str(k1c_id)},
        )
    ).json()
    second_confirm = await client.post(
        f"{BASE}/dispatches/{second['id']}/confirm",
        headers=headers,
        json={"good_qty": 4},
    )
    assert second_confirm.status_code == 200
    detail = (
        await client.get(f"{BASE}/projects/{project['id']}", headers=headers)
    ).json()
    assert detail["status"] == "completed"
    assert detail["completed_qty"] == 6 and detail["parts"][0]["completed_qty"] == 7
    listing = (
        await client.get(
            BASE + "/dispatches", headers=headers, params={"project_id": project["id"]}
        )
    ).json()
    assert listing["count"] == 2 and listing["data"][0]["printer_name"] == "K1C-1"


async def test_failed_print_and_send_failure(db, db_engine, monkeypatch):
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    printer = Printer(name="P", provider="moonraker", model="K1C")
    item = PrintFile(filename="a.gcode", size=1, sha256="a" * 64)
    project = Project(name="X", status="active")
    db.add_all([printer, item, project])
    await db.flush()
    part = Part(project_id=project.id, name="A", target_qty=10)
    db.add(part)
    await db.flush()
    from app.modules.production.models import PartFile

    db.add(PartFile(part_id=part.id, file_id=item.id))
    await db.commit()
    part_id, printer_id = part.id, printer.id

    async def broken(*_args):
        raise DomainError(status_code=503, detail="Printer agent is offline")

    monkeypatch.setattr(print_files, "send_file", broken)
    with pytest.raises(DomainError, match="offline"):
        await service.dispatch(
            sessions, part_id, printer_id, None, "op", base_url="http://x"
        )
    failed = (await db.exec(select(Dispatch))).one()
    assert failed.status == "failed" and failed.error == "Printer agent is offline"

    async def ok(*_args):
        return None

    monkeypatch.setattr(print_files, "send_file", ok)
    dispatch_id = await service.dispatch(
        sessions, part_id, printer_id, None, "op", base_url="http://x"
    )
    job = PrintJob(
        printer_id=printer_id,
        filename="a.gcode",
        state="printing",
        started_at=get_datetime_utc(),
        last_observed_at=get_datetime_utc(),
    )
    db.add(job)
    await db.commit()
    job_id = job.id
    await print_event(db, "printers.print_started", printer, "a.gcode", job_id)
    await print_event(db, "printers.print_failed", printer, "a.gcode", job_id, "failed")
    record = await db.get(Dispatch, dispatch_id)
    assert record.status == "failed" and record.error == "failed"
    assert (await db.get(Printer, printer_id)).is_held is True


async def test_plan_respects_priority_group_filament_and_model(db):
    def live(*printers, state="idle", connection="online"):
        return {
            printer.id: SimpleNamespace(state=state, connection=connection)
            for printer in printers
        }

    k1c = Printer(
        name="A",
        provider="moonraker",
        model="K1C",
        group="Farm",
        loaded_material="PETG",
    )
    other = Printer(
        name="B", provider="moonraker", model="K1C", group="Lab", loaded_material="PLA"
    )
    held = Printer(
        name="C", provider="moonraker", model="K1C", group="Farm", is_held=True
    )
    generic = PrintFile(filename="g.gcode", size=1, sha256="a" * 64)
    db.add_all([k1c, other, held, generic])
    await db.flush()
    urgent = Project(
        name="Urgent",
        status="active",
        auto_dispatch=True,
        priority=1,
        filament_type="PLA",
    )
    normal = Project(
        name="Normal",
        status="active",
        auto_dispatch=True,
        priority=5,
        printer_group="Farm",
    )
    manual = Project(name="Manual", status="active", auto_dispatch=False, priority=0)
    db.add_all([urgent, normal, manual])
    await db.flush()
    from app.modules.production.models import PartFile

    for project in (urgent, normal, manual):
        part = Part(project_id=project.id, name=project.name, target_qty=5)
        db.add(part)
        await db.flush()
        db.add(PartFile(part_id=part.id, file_id=generic.id))
    await db.commit()
    parts = {part.project_id: part.id for part in (await db.exec(select(Part))).all()}

    plan = await service.plan(db, live(k1c, other, held))
    # A (Farm, PETG) gets Normal; B (Lab, PLA) gets Urgent; held C gets nothing.
    assert sorted(plan) == sorted(
        [(parts[normal.id], k1c.id), (parts[urgent.id], other.id)]
    )
    assert await service.plan(db, live(k1c, other, state="printing")) == []
    assert await service.plan(db, live(k1c, other, connection="stale")) == []


async def test_runner_dispatches_plan_and_reports_failures(db_engine, monkeypatch):
    from app.core.event_bus import EventBus
    from app.modules.production import runner as runner_module

    bus = EventBus()
    domain_events.register_events(bus)
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    runner = runner_module.ProductionRunner(bus, sessions)
    pairs = [(uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), uuid.uuid4())]

    async def fake_overview(*_args):
        return SimpleNamespace(data=[])

    async def fake_plan(_session, _live):
        return pairs

    dispatched = []

    async def fake_dispatch(_factory, part_id, printer_id, *_args, **kwargs):
        assert kwargs["automatic"] is True
        if part_id == pairs[1][0]:
            raise DomainError(status_code=503, detail="offline")
        dispatched.append((part_id, printer_id))

    async def automatic(_session):
        return True

    monkeypatch.setattr(service, "has_automatic_projects", automatic)
    monkeypatch.setattr(runner_module, "overview", fake_overview)
    monkeypatch.setattr(service, "plan", fake_plan)
    monkeypatch.setattr(service, "dispatch", fake_dispatch)
    assert await runner.run() == 1
    assert dispatched == [pairs[0]]
    await runner.close()

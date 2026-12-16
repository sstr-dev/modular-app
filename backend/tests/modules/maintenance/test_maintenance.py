import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlmodel import select

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.modules.assets.models import Asset, AssetEvent, AssetExternalRef, AssetType
from app.modules.maintenance import reminders, service
from app.modules.maintenance.models import MaintenanceTask
from app.modules.notifications.dispatcher import notice_for
from app.modules.printers.models import Printer, PrinterLogEntry, PrintFile, PrintJob
from app.modules.users.models import User
from tests.modules.printers.test_operations import grant

pytestmark = pytest.mark.anyio
BASE = "/api/v1/maintenance"


def job(printer: Printer, hours: float, started_ago: timedelta) -> PrintJob:
    now = get_datetime_utc()
    return PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state="completed",
        print_duration=hours * 3600,
        started_at=now - started_ago,
        finished_at=now - started_ago + timedelta(hours=hours),
        last_observed_at=now,
    )


async def make_asset(db, name="Enclosure fan", status="in_use") -> Asset:
    kind = AssetType(key=f"type-{name}", name="Fan")
    db.add(kind)
    await db.flush()
    asset = Asset(type_id=kind.id, name=name, status=status)
    db.add(asset)
    await db.commit()
    return asset


@pytest.fixture
def published(monkeypatch):
    events = []

    async def publish(_session, event, data, *_args, **_kwargs):
        events.append((event, data))

    monkeypatch.setattr(domain_events, "publish", publish)
    return events


async def test_printer_tasks_permissions_and_due_state(
    client, superuser_token_headers, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    path = f"{BASE}/printers/{printer.id}/tasks"
    admin, user = superuser_token_headers, normal_user_token_headers
    last_done = (get_datetime_utc() - timedelta(days=10)).isoformat()
    # A print before the last service does not count.
    db.add_all(
        [
            job(printer, 30, timedelta(days=5)),
            job(printer, 50, timedelta(days=20)),
        ]
    )
    await db.commit()

    nozzle = {
        "name": " Clean nozzle ",
        "interval_hours": 40,
        "interval_days": 90,
        "last_done_at": last_done,
    }
    created = await client.post(path, headers=admin, json=nozzle)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "Clean nozzle" and body["printer_id"] == str(printer.id)
    assert body["hours_used"] == 30 and body["hours_left"] == 10
    assert body["status"] == "ok" and abs(body["progress"] - 0.75) < 1e-3

    # An interval is required; no future dates.
    assert (
        await client.post(path, headers=admin, json={"name": "None"})
    ).status_code == 422
    future = (get_datetime_utc() + timedelta(days=2)).isoformat()
    assert (
        await client.post(
            path,
            headers=admin,
            json={"name": "Later", "interval_days": 7, "last_done_at": future},
        )
    ).status_code == 422

    # Reading needs printers:read + details; creating also maintenance:manage.
    assert (await client.get(path, headers=user)).status_code == 403
    await grant(db, "printers:read", "printers:details")
    belts_body = {"name": "Belts", "interval_days": 7, "last_done_at": last_done}
    assert (await client.post(path, headers=user, json=belts_body)).status_code == 403
    await grant(db, "maintenance:manage")
    belts = await client.post(path, headers=user, json=belts_body)
    assert belts.status_code == 201 and belts.json()["status"] == "due"
    listed = (await client.get(path, headers=user)).json()
    assert [item["name"] for item in listed] == ["Belts", "Clean nozzle"]

    task_id = belts.json()["id"]
    changed = await client.put(
        f"{BASE}/tasks/{task_id}",
        headers=user,
        json={"name": "Belts", "interval_days": 30},
    )
    assert changed.status_code == 200
    # Missing last_done_at keeps the current one.
    assert changed.json()["status"] == "ok"
    assert changed.json()["last_done_at"] == belts.json()["last_done_at"]

    # Done needs maintenance:perform; releasing also printers:operate.
    done_path = f"{BASE}/tasks/{body['id']}/done"
    assert (await client.post(done_path, headers=user, json={})).status_code == 403
    await grant(db, "maintenance:perform")
    assert (
        await client.post(done_path, headers=user, json={"release": True})
    ).status_code == 403
    done = await client.post(done_path, headers=user, json={"note": "New nozzle"})
    assert done.status_code == 200
    assert done.json()["hours_used"] == 0 and done.json()["status"] == "ok"
    entry = (await db.exec(select(PrinterLogEntry))).one()
    assert entry.kind == "maintenance" and entry.note == "Clean nozzle: New nozzle"

    assert (
        await client.delete(f"{BASE}/tasks/{task_id}", headers=user)
    ).status_code == 200
    assert len((await client.get(path, headers=user)).json()) == 1
    assert (
        await client.get(f"{BASE}/printers/{printer.id}x/tasks", headers=user)
    ).status_code == 422


async def test_asset_tasks(client, normal_user_token_headers, db):
    asset = await make_asset(db)
    path = f"{BASE}/assets/{asset.id}/tasks"
    user = normal_user_token_headers
    await grant(db, "maintenance:manage", "maintenance:perform")
    # Asset tasks need assets:read, even with the maintenance permissions.
    assert (await client.get(path, headers=user)).status_code == 403
    await grant(db, "assets:read")
    # Print hours and holding apply to printers only.
    for extra in ({"interval_hours": 10}, {"interval_days": 5, "hold_when_due": True}):
        assert (
            await client.post(path, headers=user, json={"name": "X", **extra})
        ).status_code == 422
    old = (get_datetime_utc() - timedelta(days=200)).isoformat()
    created = await client.post(
        path,
        headers=user,
        json={"name": "Replace filter", "interval_days": 180, "last_done_at": old},
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "due" and created.json()["hours_left"] is None
    # A task of an asset the user cannot read is hidden behind 403.
    printer = Printer(name="Hidden", provider="moonraker")
    db.add(printer)
    await db.commit()
    hidden = MaintenanceTask(printer_id=printer.id, name="Oil", interval_days=5)
    db.add(hidden)
    await db.commit()
    assert (
        await client.post(f"{BASE}/tasks/{hidden.id}/done", headers=user, json={})
    ).status_code == 403

    done = await client.post(
        f"{BASE}/tasks/{created.json()['id']}/done",
        headers=user,
        json={"note": "HEPA swapped"},
    )
    assert done.status_code == 200 and done.json()["status"] == "ok"
    event = (await db.exec(select(AssetEvent))).one()
    assert event.kind == "maintenance" and event.note == "Replace filter: HEPA swapped"
    user_id = (await db.exec(select(User.id).where(User.is_superuser == False))).one()  # noqa: E712
    assert event.actor_id == user_id
    history = await client.get(f"/api/v1/assets/{asset.id}/events", headers=user)
    assert history.status_code == 200
    assert history.json()["data"][0]["kind"] == "maintenance"


async def test_sweep_notifies_once_and_holds(db, published):
    printer = Printer(name="Alpha", provider="moonraker")
    quiet = Printer(name="Beta", provider="moonraker")
    db.add_all([printer, quiet])
    await db.commit()
    fan = await make_asset(db)
    retired = await make_asset(db, "Old fan", status="retired")
    now = get_datetime_utc()
    task = MaintenanceTask(
        printer_id=printer.id,
        name="Lubricate rods",
        interval_hours=10,
        hold_when_due=True,
        last_done_at=now - timedelta(days=3),
    )
    old = now - timedelta(days=40)
    db.add_all(
        [
            task,
            MaintenanceTask(
                printer_id=quiet.id,
                name="Check belts",
                interval_days=30,
                last_done_at=now - timedelta(days=3),
            ),
            MaintenanceTask(
                asset_id=fan.id, name="Clean fan", interval_days=30, last_done_at=old
            ),
            MaintenanceTask(
                asset_id=retired.id, name="Clean", interval_days=30, last_done_at=old
            ),
            job(printer, 12, timedelta(days=2)),
        ]
    )
    await db.commit()

    assert await reminders.sweep(db) == 2
    events = {event: data for event, data in published if event.endswith("_due")}
    data = events["printers.maintenance_due"]
    assert data.task_name == "Lubricate rods" and data.held is True
    assert data.hours_used == 12 and data.interval_hours == 10
    notice = notice_for("printers.maintenance_due", data)
    assert notice.title == "Alpha: maintenance due"
    assert "12 of 10 print hours" in notice.message and "held" in notice.message
    asset_event = events["assets.maintenance_due"]
    assert asset_event.title == "Enclosure fan"
    assert asset_event.detail == "Maintenance due: Clean fan"
    assert (
        notice_for("assets.maintenance_due", asset_event).title
        == "Asset maintenance due: Enclosure fan"
    )
    await db.refresh(printer)
    assert printer.is_held is True

    # Only once per due period.
    assert await reminders.sweep(db) == 0
    assert await service.due_printers(db) == {printer.id}

    # Done + release: printer free again.
    actor = (await db.exec(select(User))).first()
    assert actor is not None
    await service.complete_task(
        db,
        task,
        service.MaintenanceDoneInput(release=True),
        actor,
        may_release=True,
    )
    await db.refresh(printer)
    assert printer.is_held is False
    assert await service.due_printers(db) == set()
    kinds = [
        entry.kind
        for entry in (
            await db.exec(
                select(PrinterLogEntry).order_by(PrinterLogEntry.created_at)  # type: ignore[arg-type]
            )
        ).all()
    ]
    assert kinds == ["hold", "maintenance", "release"]


async def test_auto_dispatch_skips_printer_with_due_holding_task(db):
    from app.modules.production import service as production
    from app.modules.production.models import Part, PartFile, Project

    blocked = Printer(name="A", provider="moonraker")
    free = Printer(name="B", provider="moonraker")
    generic = PrintFile(filename="g.gcode", size=1, sha256="a" * 64)
    db.add_all([blocked, free, generic])
    await db.flush()
    project = Project(name="Run", status="active", auto_dispatch=True, priority=1)
    db.add(project)
    await db.flush()
    part = Part(project_id=project.id, name="Bracket", target_qty=10)
    db.add(part)
    await db.flush()
    db.add(PartFile(part_id=part.id, file_id=generic.id))
    old = get_datetime_utc() - timedelta(days=40)
    # Due but not holding: still dispatched; due and holding: skipped.
    db.add_all(
        [
            MaintenanceTask(
                printer_id=blocked.id,
                name="Replace PTFE",
                interval_days=30,
                hold_when_due=True,
                last_done_at=old,
            ),
            MaintenanceTask(
                printer_id=free.id, name="Wipe bed", interval_days=30, last_done_at=old
            ),
        ]
    )
    await db.commit()
    live = {
        printer.id: SimpleNamespace(state="idle", connection="online")
        for printer in (blocked, free)
    }
    assert await production.plan(db, live) == [(part.id, free.id)]  # type: ignore[arg-type]


async def test_overview_filters_by_status_kind_and_permission(
    client, superuser_token_headers, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="moonraker", is_held=True)
    inactive = Printer(name="Gone", provider="moonraker", is_active=False)
    db.add_all([printer, inactive])
    await db.commit()
    fan = await make_asset(db)
    retired = await make_asset(db, "Old fan", status="retired")
    now = get_datetime_utc()

    def task(name, days_ago, **subject):
        return MaintenanceTask(
            name=name,
            interval_days=10,
            last_done_at=now - timedelta(days=days_ago),
            **subject,
        )

    db.add_all(
        [
            task("Belts", 12, printer_id=printer.id),
            task("Nozzle", 1, printer_id=printer.id),
            task("Old", 30, printer_id=inactive.id),
            task("Filter", 9.5, asset_id=fan.id),
            task("Dust", 30, asset_id=retired.id),
        ]
    )
    await db.commit()
    path = f"{BASE}/tasks"

    items = (await client.get(path, headers=superuser_token_headers)).json()
    assert [(i["name"], i["status"], i["subject_name"]) for i in items] == [
        ("Belts", "due", "Alpha"),
        ("Filter", "soon", "Enclosure fan"),
    ]
    assert items[0]["subject_kind"] == "printer" and items[0]["printer_held"] is True
    assert items[1]["subject_kind"] == "asset" and items[1]["printer_held"] is None

    every = await client.get(
        path,
        headers=superuser_token_headers,
        params={"status": ["ok", "due", "soon"], "kind": "printer"},
    )
    assert [i["name"] for i in every.json()] == ["Belts", "Nozzle"]

    # Each kind needs its read permissions; without any the list is empty.
    user = normal_user_token_headers
    assert (await client.get(path, headers=user)).json() == []
    await grant(db, "assets:read")
    assert [i["name"] for i in (await client.get(path, headers=user)).json()] == [
        "Filter"
    ]
    assert (
        await client.get(path, headers=user, params={"status": "late"})
    ).status_code == 422


async def test_linked_tasks_show_the_other_side(
    client, superuser_token_headers, normal_user_token_headers, db
):
    printer = Printer(name="Alpha", provider="moonraker")
    alone = Printer(name="Beta", provider="moonraker")
    db.add_all([printer, alone])
    await db.commit()
    asset = await make_asset(db, "Alpha (asset)")
    db.add(
        AssetExternalRef(
            asset_id=asset.id,
            system="internal",
            object_type="printer",
            external_id=str(printer.id),
        )
    )
    now = get_datetime_utc()
    db.add_all(
        [
            MaintenanceTask(
                printer_id=printer.id,
                name="Nozzle",
                interval_days=10,
                last_done_at=now - timedelta(days=12),
            ),
            # The linked asset keeps its own tasks.
            MaintenanceTask(
                asset_id=asset.id,
                name="Enclosure filter",
                interval_days=90,
                last_done_at=now,
            ),
            MaintenanceTask(asset_id=asset.id, name="Fan", interval_days=30),
        ]
    )
    await db.commit()
    admin = superuser_token_headers

    from_printer = await client.get(
        f"{BASE}/printers/{printer.id}/linked-tasks", headers=admin
    )
    assert from_printer.status_code == 200
    assert {i["name"] for i in from_printer.json()} == {"Enclosure filter", "Fan"}
    assert {i["subject_name"] for i in from_printer.json()} == {"Alpha (asset)"}
    from_asset = (
        await client.get(f"{BASE}/assets/{asset.id}/linked-tasks", headers=admin)
    ).json()
    assert [(i["name"], i["subject_kind"], i["status"]) for i in from_asset] == [
        ("Nozzle", "printer", "due")
    ]
    assert (
        await client.get(f"{BASE}/printers/{alone.id}/linked-tasks", headers=admin)
    ).json() == []

    # The other side needs its own read permission; otherwise the list is empty.
    user = normal_user_token_headers
    await grant(db, "assets:read")
    path = f"{BASE}/assets/{asset.id}/linked-tasks"
    assert (await client.get(path, headers=user)).json() == []
    assert (
        await client.get(f"{BASE}/printers/{printer.id}/linked-tasks", headers=user)
    ).status_code == 403
    await grant(db, "printers:read", "printers:details")
    assert [i["name"] for i in (await client.get(path, headers=user)).json()] == [
        "Nozzle"
    ]


async def test_copy_tasks_skips_existing_names_and_checks_kinds(
    client, normal_user_token_headers, db
):
    source = Printer(name="Alpha", provider="moonraker")
    target = Printer(name="Beta", provider="moonraker")
    other = Printer(name="Gamma", provider="moonraker")
    db.add_all([source, target, other])
    await db.commit()
    fan = await make_asset(db)
    old = get_datetime_utc() - timedelta(days=50)
    nozzle = MaintenanceTask(
        printer_id=source.id,
        name="Nozzle",
        description="Swap it",
        interval_hours=200,
        hold_when_due=True,
        last_done_at=old,
    )
    belts = MaintenanceTask(
        printer_id=source.id, name="Belts", interval_days=90, last_done_at=old
    )
    db.add_all(
        [
            nozzle,
            belts,
            MaintenanceTask(printer_id=target.id, name="belts", interval_days=7),
        ]
    )
    await db.commit()
    user = normal_user_token_headers
    body = {
        "task_ids": [str(nozzle.id), str(belts.id)],
        "targets": {"kind": "printer", "ids": [str(target.id), str(other.id)]},
    }
    path = f"{BASE}/tasks/copy"
    await grant(db, "printers:read", "printers:details")
    assert (await client.post(path, headers=user, json=body)).status_code == 403
    await grant(db, "maintenance:manage")
    copied = await client.post(path, headers=user, json=body)
    assert copied.status_code == 200, copied.text
    assert copied.json() == {"created": 3, "skipped": 1, "targets": 2}
    rows = (await client.get(f"{BASE}/printers/{target.id}/tasks", headers=user)).json()
    new = next(row for row in rows if row["name"] == "Nozzle")
    # Copies count from now and keep the fields.
    assert new["status"] == "ok" and new["hours_used"] == 0
    assert new["hold_when_due"] is True and new["description"] == "Swap it"
    assert [r["interval_days"] for r in rows if r["name"] == "belts"] == [7]

    # Print hours do not go to assets; asset targets need assets:read too.
    to_asset = {
        "task_ids": [str(belts.id)],
        "targets": {"kind": "asset", "ids": [str(fan.id)]},
    }
    assert (await client.post(path, headers=user, json=to_asset)).status_code == 403
    await grant(db, "assets:read")
    assert (await client.post(path, headers=user, json=to_asset)).json()["created"] == 1
    to_asset["task_ids"] = [str(nozzle.id)]
    assert (await client.post(path, headers=user, json=to_asset)).status_code == 422
    to_asset["task_ids"] = [str(belts.id)]
    to_asset["targets"]["ids"] = [str(uuid.uuid4())]
    assert (await client.post(path, headers=user, json=to_asset)).status_code == 404


async def test_templates_crud_and_apply(client, superuser_token_headers, db):
    printers = [Printer(name=f"P{i}", provider="moonraker") for i in range(2)]
    db.add_all(printers)
    await db.commit()
    fan = await make_asset(db)
    admin = superuser_token_headers
    template = {
        "kind": "printer",
        "name": " Core One ",
        "tasks": [
            {"name": "Nozzle", "interval_hours": 200, "hold_when_due": True},
            {"name": "Belts", "interval_days": 90},
        ],
    }
    created = await client.post(f"{BASE}/templates", headers=admin, json=template)
    assert created.status_code == 201, created.text
    tid = created.json()["id"]
    assert created.json()["name"] == "Core One"
    assert created.json()["tasks"][0]["interval_hours"] == 200
    assert (
        await client.post(
            f"{BASE}/templates", headers=admin, json={**template, "name": "core one"}
        )
    ).status_code == 409
    # Assets: no print hours; duplicate task names are refused.
    assert (
        await client.post(
            f"{BASE}/templates", headers=admin, json={**template, "kind": "asset"}
        )
    ).status_code == 422
    dup = {
        "kind": "asset",
        "name": "Fan",
        "tasks": [{"name": "A", "interval_days": 1}] * 2,
    }
    assert (
        await client.post(f"{BASE}/templates", headers=admin, json=dup)
    ).status_code == 422
    asset_template = await client.post(
        f"{BASE}/templates",
        headers=admin,
        json={
            "kind": "asset",
            "name": "Fan",
            "tasks": [{"name": "Clean", "interval_days": 30}],
        },
    )
    assert asset_template.status_code == 201

    listed = (
        await client.get(f"{BASE}/templates", headers=admin, params={"kind": "printer"})
    ).json()
    assert [item["name"] for item in listed] == ["Core One"]

    apply = f"{BASE}/templates/{tid}/apply"
    ids = [str(printer.id) for printer in printers]
    assert (await client.post(apply, headers=admin, json={"ids": ids})).json() == {
        "created": 4,
        "skipped": 0,
        "targets": 2,
    }
    assert (await client.post(apply, headers=admin, json={"ids": ids})).json()[
        "skipped"
    ] == 4
    # The template's kind decides the targets: an asset id is not a printer.
    assert (
        await client.post(apply, headers=admin, json={"ids": [str(fan.id)]})
    ).status_code == 404

    changed = await client.put(
        f"{BASE}/templates/{tid}",
        headers=admin,
        json={
            **template,
            "name": "Core One v2",
            "tasks": [{"name": "Fans", "interval_days": 30}],
        },
    )
    assert changed.status_code == 200 and changed.json()["name"] == "Core One v2"
    assert (
        await client.put(
            f"{BASE}/templates/{tid}", headers=admin, json={**template, "kind": "asset"}
        )
    ).status_code == 422
    assert (
        await client.delete(f"{BASE}/templates/{tid}", headers=admin)
    ).status_code == 200
    # Tasks added from it stay.
    count = len(
        (
            await db.exec(
                select(MaintenanceTask).where(
                    MaintenanceTask.printer_id == printers[0].id
                )
            )
        ).all()
    )
    assert count == 2


async def test_templates_need_manage(client, normal_user_token_headers):
    assert (
        await client.get(f"{BASE}/templates", headers=normal_user_token_headers)
    ).status_code == 403


def test_seeded_templates_are_valid():
    """The templates seeded by the migration pass the API's rules."""
    import importlib.util
    from pathlib import Path

    from app.modules.maintenance.service import check_fields
    from app.modules.maintenance.templates import MaintenanceTemplateFields

    path = next(
        Path(__file__)
        .parents[3]
        .glob("alembic/versions/**/*_seed_maintenance_templates.py")
    )
    spec = importlib.util.spec_from_file_location("seed_templates", path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    seen = set()
    for template_id, kind, name, tasks in migration.TEMPLATES:
        body = MaintenanceTemplateFields.model_validate(
            {"kind": kind, "name": name, "tasks": tasks}
        )
        for item in body.tasks:
            check_fields(body.kind, item)
        # Stored as the API stores it.
        assert [item.model_dump(mode="json") for item in body.tasks] == tasks
        seen.add((kind, name.lower()))
        uuid.UUID(template_id)
    assert len(seen) == len(migration.TEMPLATES) == 9

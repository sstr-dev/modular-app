"""Measured spool weights, failed usage bookings and NFC scan actions."""

import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus
from app.modules.audit.models import AuditLog
from app.modules.printers.models import Printer, PrinterLogEntry, PrintJob
from app.modules.printers.nfc import scans as tag_scans
from tests.modules.printers.inventory_data import FILAMAN_SPOOL, SPOOLS
from tests.modules.printers.test_inventory import job_for
from tests.modules.printers.test_nfc import INSTANCE, reader  # noqa: F401

pytestmark = pytest.mark.anyio
INV = "/api/v1/spool-inventory"


async def test_filaman_measurement_preview_and_apply(
    client, superuser_token_headers, db, fake_filaman, settings, monkeypatch
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    headers = superuser_token_headers
    url = f"{INV}/spools/21/measurement"
    # Without a tare the remaining weight is unknown and nothing is written.
    preview = (
        await client.post(url, headers=headers, json={"gross_weight_g": 1000})
    ).json()
    assert preview["tare_g"] is None and preview["remaining_after_g"] is None
    refused = await client.post(
        url, headers=headers, json={"gross_weight_g": 1000, "apply": True}
    )
    assert refused.status_code == 422 and "empty spool" in refused.json()["detail"]

    fake_filaman.routes[("GET", "/spools/21")] = {
        **FILAMAN_SPOOL,
        "empty_spool_weight_g": 210,
    }
    fake_filaman.routes[("POST", "/spools/21/measurements")] = {"id": 5}
    preview = (
        await client.post(url, headers=headers, json={"gross_weight_g": 812.4})
    ).json()
    assert (preview["tare_g"], preview["remaining_before_g"]) == (210, 790.5)
    assert preview["remaining_after_g"] == 602.4 and not preview["applied"]
    assert not [call for call in fake_filaman.calls if call[0] == "POST"]

    applied = (
        await client.post(
            url,
            headers=headers,
            json={"gross_weight_g": 812.4, "apply": True, "source": "scale"},
        )
    ).json()
    assert applied["applied"] and applied["spool"]["id"] == 21
    [post] = [call for call in fake_filaman.calls if call[0] == "POST"]
    assert post[2]["json"] == {
        "measured_weight_g": 812.4,
        "note": "Weighed 812.4 g (scale)",
    }
    log = (await db.exec(select(AuditLog))).all()[-1]
    assert log.action == "inventory.spool_measured" and "#21" in log.message


async def test_spoolman_measurement(client, superuser_token_headers, fake):
    fake.routes[("GET", "/spool/7")] = {**SPOOLS[7], "spool_weight": 250}
    fake.routes[("PUT", "/spool/7/measure")] = SPOOLS[7]
    result = (
        await client.post(
            f"{INV}/spools/7/measurement",
            headers=superuser_token_headers,
            json={"gross_weight_g": 900, "apply": True},
        )
    ).json()
    assert result["remaining_after_g"] == 650 and result["applied"]
    assert fake.writes()[-1][2]["json"] == {"weight": 900}


async def test_measurement_permissions(client, normal_user_token_headers, fake):
    del fake
    denied = await client.post(
        f"{INV}/spools/7/measurement",
        headers=normal_user_token_headers,
        json={"gross_weight_g": 900},
    )
    assert denied.status_code == 403


async def test_pending_usage_retry_and_dismiss(
    client, superuser_token_headers, db, fake
):
    headers = superuser_token_headers
    printer = Printer(name="K1C", provider="moonraker", tool_count=2)
    db.add(printer)
    await db.commit()
    failed = {
        "spool_provider": "spoolman",
        "spool_id": 7,
        "used_mm": 1200.0,
        "error": "Spoolman is unreachable (ConnectError)",
    }
    job = job_for(
        printer,
        "part.gcode",
        filament_usage=[
            {"tool": 0, **failed},
            {"tool": 1, **failed, "spool_id": 8},
        ],
    )
    job.usage_recorded_at = get_datetime_utc()
    db.add(job)
    await db.commit()

    pending = (await client.get(f"{INV}/pending-usage", headers=headers)).json()
    assert [(item["tool"], item["spool_id"]) for item in pending] == [(0, 7), (1, 8)]
    assert pending[0]["printer_name"] == "K1C"

    retried = await client.post(
        f"{INV}/pending-usage/{job.id}/0/retry", headers=headers
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["reported"] and retried.json()["error"] is None
    assert fake.writes()[-1][1:] == ("/spool/7/use", {"json": {"use_length": 1200.0}})
    again = await client.post(f"{INV}/pending-usage/{job.id}/0/retry", headers=headers)
    assert again.status_code == 409  # booked: never sent twice

    fake.fail = True
    still = await client.post(f"{INV}/pending-usage/{job.id}/1/retry", headers=headers)
    assert still.status_code == 502
    fake.fail = False
    dismissed = await client.post(
        f"{INV}/pending-usage/{job.id}/1/dismiss", headers=headers
    )
    assert dismissed.json()["dismissed"]
    assert (await client.get(f"{INV}/pending-usage", headers=headers)).json() == []
    await db.refresh(job)
    assert [entry["reported"] for entry in job.filament_usage] == [True, False]
    notes = [row.note for row in (await db.exec(select(PrinterLogEntry))).all()]
    assert any("on retry" in note for note in notes)
    assert any("dismissed" in note for note in notes)
    unknown = await client.post(
        f"{INV}/pending-usage/{uuid.uuid4()}/0/retry", headers=headers
    )
    assert unknown.status_code == 404


def scan_event(uid: str | None, present: bool = True, topic: str = "nfc.tag"):
    return domain_events.AgentDataReceived(
        agent_id=uuid.uuid4(),
        agent_type="printer",
        message_id=uuid.uuid4(),
        message_type="event",
        topic=topic,
        instance_id=INSTANCE,
        payload={"present": present, "uid": uid},
    )


async def _clear_scans():
    from app.modules.agents.store import communication_store

    async with communication_store() as store:
        await store.redis.delete(tag_scans._key(store))


@pytest.mark.usefixtures("redis_available")
async def test_scans_and_reader_action(
    client,
    superuser_token_headers,
    db,
    db_engine,
    fake,
    reader,  # noqa: F811
    monkeypatch,
):
    del reader, fake  # fake: Spoolman with spool 7
    headers = superuser_token_headers
    await _clear_scans()
    notified = []

    async def notify():
        notified.append(True)

    monkeypatch.setattr("app.modules.printers.service.notify_dashboard", notify)
    printer = Printer(name="XL", provider="prusalink", tool_count=2)
    db.add(printer)
    await db.commit()
    await client.put(
        "/api/v1/nfc/tags/04A1B2C3D4E5F6", headers=headers, json={"spool_id": 7}
    )

    bus = EventBus()
    domain_events.register_events(bus)
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    watcher = tag_scans.ScanWatcher(bus, sessions)
    # Only placed tags on nfc.tag count.
    await bus.emit("agents.data_received", scan_event("X", present=False))
    await bus.emit("agents.data_received", scan_event("X", topic="nfc.other"))
    await bus.emit("agents.data_received", scan_event("04:a1:b2:c3:d4:e5:f6"))
    [scan] = (await client.get("/api/v1/nfc/scans", headers=headers)).json()
    assert scan["reader_name"] == "Omnikey" and scan["owner"]["spool"]["id"] == 7
    assert scan["action"] is None  # no reader action yet
    later = await client.get(
        "/api/v1/nfc/scans", headers=headers, params={"after": scan["at"]}
    )
    assert later.json() == []

    action = await client.put(
        f"/api/v1/nfc/reader-actions/{INSTANCE}",
        headers=headers,
        json={"printer_id": str(printer.id), "tool": 1},
    )
    assert action.status_code == 200, action.text
    bad_tool = await client.put(
        f"/api/v1/nfc/reader-actions/{INSTANCE}",
        headers=headers,
        json={"printer_id": str(printer.id), "tool": 5},
    )
    assert bad_tool.status_code == 422
    listed = (await client.get("/api/v1/nfc/reader-actions", headers=headers)).json()
    assert listed[0]["tool"] == 1

    await bus.emit("agents.data_received", scan_event("04A1B2C3D4E5F6"))
    watcher.close()
    newest = (await client.get("/api/v1/nfc/scans", headers=headers)).json()[0]
    assert newest["action"] == "Spool #7 assigned to XL T1", newest
    assert notified
    await db.refresh(printer)
    assert printer.tools[1]["spool_id"] == 7

    # Unassigned tags are shown, without action.
    await _clear_scans()
    async with sessions() as session:
        scan = await tag_scans.handle_scan(session, INSTANCE, "0400000000AA")
    assert scan.owner.source is None and scan.action is None and scan.error is None
    assert (await db.exec(select(PrintJob))).all() == []


@pytest.mark.usefixtures("redis_available", "client")
async def test_scans_are_pushed_over_rpc(
    db,
    db_engine,
    normal_user_token_headers,
    reader,  # noqa: F811
    settings,
):
    import asyncio
    import json

    from app.modules.rbac.models import Permission, UserPermission
    from app.modules.users.models import User
    from tests.modules.printers.test_dashboard_live import connection, receive, send

    del reader, settings
    await _clear_scans()
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    permission = Permission(key="printers:read", category="printers")
    db.add(permission)
    await db.flush()
    db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with sessions() as session:
        await tag_scans.handle_scan(session, INSTANCE, "0400000000AA")  # old scan
    token = normal_user_token_headers["Authorization"].split(" ", 1)[1]
    async with connection() as (incoming, outgoing):
        assert (await receive(outgoing))["type"] == "websocket.accept"
        await send(incoming, "auth.login", {"token": token})
        await receive(outgoing)
        await send(incoming, "nfc.scans.subscribe", identity=2)
        subscribed = json.loads((await receive(outgoing))["text"])
        assert subscribed["result"]["subscription"]
        ready = json.loads((await receive(outgoing))["text"])["params"]
        assert ready["type"] == "ready" and ready["latest"]
        async with sessions() as session:
            await tag_scans.handle_scan(session, INSTANCE, "0400000000BB")
        frame = json.loads((await asyncio.wait_for(receive(outgoing), 5))["text"])
        params = frame["params"]
        assert frame["method"] == "nfc.scans" and params["type"] == "scans"
        # Only the new scan; the one from before subscribing is not sent.
        assert [scan["uid"] for scan in params["scans"]] == ["0400000000BB"]
        assert params["scans"][0]["reader_name"] == "Omnikey"

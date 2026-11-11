from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.modules.printers.models import Printer, PrintFile
from app.modules.production import projection
from app.modules.production.config import get_settings
from app.modules.production.models import Part, PartFile, Project

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)


def view(state="idle", connection="online", **values):
    return SimpleNamespace(
        state=state,
        connection=connection,
        filename=values.get("filename"),
        estimated_duration=values.get("estimated_duration"),
        print_duration=values.get("print_duration"),
    )


def test_next_staffed():
    # Staffed hours are server local time.
    local = datetime(2026, 11, 11, 12, 0).astimezone()
    staffed = (6 * 60, 22 * 60)
    inside = local.replace(hour=10)
    assert projection.next_staffed(inside, staffed) == inside
    late = local.replace(hour=23, minute=30)
    assert projection.next_staffed(late, staffed) == (
        local.replace(hour=6, minute=0) + timedelta(days=1)
    )
    early = local.replace(hour=3)
    assert projection.next_staffed(early, staffed) == local.replace(hour=6)
    assert projection.next_staffed(late, None) == late


async def test_projection_replays_dispatch_rules(db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "PRODUCTION_STAFFED_HOURS", "")
    monkeypatch.setattr(settings, "PRODUCTION_CHANGEOVER_MINUTES", 15)
    busy = Printer(name="A", provider="moonraker", model="K1C")
    idle = Printer(name="B", provider="moonraker", model="K1C")
    held = Printer(name="C", provider="moonraker", model="K1C", is_held=True)
    offline = Printer(name="D", provider="moonraker", model="K1C")
    item = PrintFile(
        filename="4x.gcode",
        size=1,
        sha256="a" * 64,
        parts_per_plate=4,
        estimated_seconds=3600,
        printer_model="K1C",
    )
    project = Project(name="Run", status="active", auto_dispatch=True)
    db.add_all([busy, idle, held, offline, item, project])
    await db.flush()
    part = Part(project_id=project.id, name="Clip", target_qty=10)
    db.add(part)
    await db.flush()
    db.add(PartFile(part_id=part.id, file_id=item.id))
    await db.commit()
    live = {
        busy.id: view("printing", estimated_duration=3600, print_duration=1800),
        idle.id: view(),
        held.id: view(),
        offline.id: view(connection="offline"),
    }
    result = await projection.project_schedule(db, live, NOW, 48)
    lanes = {lane.name: lane for lane in result.printers}
    assert lanes["D"].status == "unavailable" and lanes["D"].blocks == []
    assert lanes["A"].blocks[0].kind == "current"
    assert lanes["A"].blocks[0].end == NOW + timedelta(minutes=30)
    assert lanes["C"].status == "blocked" and lanes["C"].blocks[0].kind == "operator"
    # 10 parts at 4 per plate = 3 plates: B now, A after its print + changeover,
    # C after the operator step; the target is then covered.
    projected = [
        (lane.name, block.start)
        for lane in result.printers
        for block in lane.blocks
        if block.kind == "projected"
    ]
    assert sorted(projected) == sorted(
        [
            ("B", NOW),
            ("C", NOW + timedelta(minutes=15)),
            ("A", NOW + timedelta(minutes=45)),
        ]
    )
    finish = result.projects[0]
    assert finish.remaining_qty == 0
    assert finish.finish_at == NOW + timedelta(minutes=105)

from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.modules.printers.models import Printer, PrinterLogEntry, PrintJob
from app.modules.printers.power import auto_power, home_assistant
from app.modules.printers.power import live as plug_live
from tests.modules.printers.test_energy import SWITCH, ha  # noqa: F401

pytestmark = pytest.mark.anyio


def view(printer_id, connection="online", state="complete", nozzle=40.0):
    return SimpleNamespace(
        id=printer_id,
        connection=connection,
        state=state,
        temperatures=[
            SimpleNamespace(name="nozzle", current=nozzle, target=0),
            SimpleNamespace(name="bed", current=80.0, target=0),
        ],
    )


def views(monkeypatch, *items):
    async def fake(_session, printer_id=None):
        return [item for item in items if printer_id is None or item.id == printer_id]

    monkeypatch.setattr(plug_live, "_live_views", fake)


def test_auto_off_needs_a_switch():
    with pytest.raises(ValidationError, match="switch entity"):
        home_assistant.EnergyMeter(power_entity="sensor.plug_power", auto_off=True)


async def test_switches_off_once_after_cooling(db, ha, monkeypatch):  # noqa: F811
    meter = {"switch_entity": SWITCH, "auto_off": True, "auto_off_below_c": 50}
    printer = Printer(name="K1C", provider="moonraker", energy_meter=meter)
    manual = Printer(
        name="Manual", provider="moonraker", energy_meter={"switch_entity": SWITCH}
    )
    db.add_all([printer, manual])
    await db.flush()
    now = get_datetime_utc()
    for item in (printer, manual):
        db.add(
            PrintJob(
                printer_id=item.id,
                filename="part.gcode",
                state="completed",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(minutes=10),
                last_observed_at=now,
            )
        )
    await db.commit()

    # Still hot: nothing happens.
    views(monkeypatch, view(printer.id, nozzle=120), view(manual.id))
    assert await auto_power.sweep(db) == 0
    # Cooled down: switched off; the manual printer is left alone.
    views(monkeypatch, view(printer.id), view(manual.id))
    assert await auto_power.sweep(db) == 1
    assert ("/api/services/switch/turn_off", {"entity_id": SWITCH}) in ha
    entry = (
        await db.exec(
            select(PrinterLogEntry).where(PrinterLogEntry.kind == "power_off")
        )
    ).one()
    assert entry.note == f"Power off after print (part.gcode, hotend 40 °C, {SWITCH})"
    # Only once per print, even if turned on again.
    assert await auto_power.sweep(db) == 0


@pytest.mark.parametrize(
    ("state", "finished_minutes", "live", "reason"),
    [
        ("failed", 10, {}, "failed prints stay on"),
        ("completed", 2, {}, "within the delay"),
        ("completed", 300, {}, "too long ago"),
        ("completed", 10, {"connection": "offline"}, "offline"),
        ("completed", 10, {"state": "printing"}, "printing again"),
        ("completed", 10, {"nozzle": None}, "no temperature"),
    ],
)
async def test_does_not_switch_off(
    db,
    ha,  # noqa: F811, ARG001
    monkeypatch,
    state,
    finished_minutes,
    live,
    reason,
):
    meter = {"switch_entity": SWITCH, "auto_off": True, "auto_off_delay_minutes": 5}
    printer = Printer(name="K1C", provider="moonraker", energy_meter=meter)
    db.add(printer)
    await db.flush()
    now = get_datetime_utc()
    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="part.gcode",
            state=state,
            started_at=now - timedelta(minutes=finished_minutes + 60),
            finished_at=now - timedelta(minutes=finished_minutes),
            last_observed_at=now,
        )
    )
    await db.commit()
    views(monkeypatch, view(printer.id, **live))
    assert await auto_power.sweep(db) == 0, reason


@pytest.mark.parametrize("state", ["failed", "cancelled"])
async def test_switches_off_after_failed_when_enabled(
    db,
    ha,  # noqa: F811
    monkeypatch,
    state,
):
    meter = {
        "switch_entity": SWITCH,
        "auto_off": True,
        "auto_off_after_failed": True,
    }
    printer = Printer(name="K1C", provider="moonraker", energy_meter=meter)
    db.add(printer)
    await db.flush()
    now = get_datetime_utc()
    db.add(
        PrintJob(
            printer_id=printer.id,
            filename="part.gcode",
            state=state,
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=10),
            last_observed_at=now,
        )
    )
    await db.commit()
    views(monkeypatch, view(printer.id))
    assert await auto_power.sweep(db) == 1
    assert ("/api/services/switch/turn_off", {"entity_id": SWITCH}) in ha
    entry = (
        await db.exec(
            select(PrinterLogEntry).where(PrinterLogEntry.kind == "power_off")
        )
    ).one()
    assert entry.note.startswith(f"Power off after {state} print (part.gcode")

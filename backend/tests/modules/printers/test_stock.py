import pytest
from sqlmodel import select

from app.modules.printers.inventory import stock
from app.modules.printers.inventory.base import Spool
from app.modules.printers.models import FilamentType, Printer, PrinterLogEntry

pytestmark = pytest.mark.anyio


def spool(remaining, material="PLA"):
    return Spool(
        id=7,
        name="Galaxy Black",
        material=material,
        remaining_weight=remaining,
        diameter_mm=1.75,
        density=1.24,
    )


async def test_thresholds_and_marking(db):
    db.add(FilamentType(name="PETG", low_stock_g=250))
    await db.commit()
    marked = await stock.mark(
        db, "spoolman", [spool(90), spool(150), spool(200, "PETG"), spool(None)]
    )
    # Default threshold 100 g; PETG overrides it with 250 g.
    assert [item.low_stock for item in marked] == [True, False, True, False]
    assert [item.threshold_g for item in marked] == [100, 100, 250, 100]
    # The spool's own threshold wins over material and default, per provider.
    await stock.set_threshold(db, "spoolman", 7, 500)
    await db.commit()
    own = await stock.mark(db, "spoolman", [spool(400), spool(400, "PETG")])
    assert [(item.low_stock, item.low_stock_g) for item in own] == [
        (True, 500),
        (True, 500),
    ]
    other = await stock.mark(db, "filaman", [spool(400)])
    assert other[0].low_stock is False and other[0].low_stock_g is None
    # 0 disables the warning; None clears the own value.
    await stock.set_threshold(db, "spoolman", 7, 0)
    await db.commit()
    assert not (await stock.mark(db, "spoolman", [spool(5)]))[0].low_stock
    await stock.set_threshold(db, "spoolman", 7, None)
    await db.commit()
    assert (await stock.mark(db, "spoolman", [spool(5)]))[0].low_stock


async def test_low_stock_is_reported_once_when_crossed(db, monkeypatch):
    printer = Printer(name="Alpha", provider="moonraker")
    db.add(printer)
    await db.commit()
    events = []

    async def publish(_session, name, data, *_args, **_kwargs):
        events.append((name, data))

    monkeypatch.setattr(stock.domain_events, "publish", publish)
    # 130 g before, 30 g used -> 100 g left: crossed the 100 g threshold.
    assert await stock.check_after_use(
        db, printer, "spoolman", spool(100), 0, None, 30.0
    )
    # Already low before this print: no repeated warning.
    assert not await stock.check_after_use(
        db, printer, "spoolman", spool(60), 0, None, 30.0
    )
    # Above the threshold.
    assert not await stock.check_after_use(
        db, printer, "spoolman", spool(300), 0, None, 30.0
    )
    # Length converted with diameter and density (~12 g for 4 m).
    assert await stock.check_after_use(
        db, printer, "spoolman", spool(95), 1, 4000.0, None
    )
    await db.commit()
    assert [name for name, _ in events] == ["printers.spool_low"] * 2
    assert events[0][1].remaining_g == 100
    assert events[0][1].threshold_g == 100
    assert events[1][1].tool == 1
    notes = (await db.exec(select(PrinterLogEntry.note))).all()
    assert (
        notes[0]
        == "Spoolman spool #7 PLA Galaxy Black is low: 100 g left (threshold 100 g)"
    )

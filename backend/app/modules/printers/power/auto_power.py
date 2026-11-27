"""Switch a printer's smart plug off after a completed print.

Enabled per printer on its energy meter (`auto_off`). Every minute the API
process looks at each such printer's latest recorded print: once it ended
at least `auto_off_delay_minutes` ago, the printer reports online and not
printing, and every hotend is below `auto_off_below_c`, the plug is switched
off once (log kind `power_off`, event `printers.powered_off`). Failed or
cancelled prints leave the printer on for inspection unless
`auto_off_after_failed` is set. Printers without a live
temperature reading are never switched off; after MAX_WAIT the print is no
longer considered, so a printer turned on again manually stays on.
"""

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import SessionFactory
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.integrations import homeassistant
from app.integrations.contracts import EntityStates
from app.modules.printers.models import Printer, PrinterLogEntry, PrintJob
from app.modules.printers.power import energy, smart_plug
from app.modules.printers.power import live as plug_live

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60
MAX_WAIT = timedelta(hours=3)
HOTENDS = ("nozzle", "extruder", "tool", "hotend")


def hotend_temperatures(view: Any) -> list[float]:
    return [
        reading.current
        for reading in view.temperatures
        if reading.current is not None and reading.name.lower().startswith(HOTENDS)
    ]


async def _latest_job(session: AsyncSession, printer: Printer) -> PrintJob | None:
    return (
        await session.exec(
            select(PrintJob)
            .where(PrintJob.printer_id == printer.id)
            .order_by(col(PrintJob.started_at).desc())
            .limit(1)
        )
    ).first()


async def _already_off(
    session: AsyncSession, printer: Printer, since: datetime
) -> bool:
    return (
        await session.exec(
            select(PrinterLogEntry.id).where(
                PrinterLogEntry.printer_id == printer.id,
                PrinterLogEntry.kind == "power_off",
                col(PrinterLogEntry.created_at) >= since,
            )
        )
    ).first() is not None


async def check_printer(
    session: AsyncSession, printer: Printer, ha: EntityStates
) -> str | None:
    """Switch off if due; returns the log note when switched."""
    meter = smart_plug.meter_of(printer)
    if meter is None or not meter.auto_off or not meter.switch_entity:
        return None
    job = await _latest_job(session, printer)
    ended = (
        ("completed", "failed", "cancelled")
        if meter.auto_off_after_failed
        else ("completed",)
    )
    if job is None or job.state not in ended or job.finished_at is None:
        return None
    finished = energy._aware(job.finished_at)
    waited = get_datetime_utc() - finished
    if waited < timedelta(minutes=meter.auto_off_delay_minutes) or waited > MAX_WAIT:
        return None
    if await _already_off(session, printer, finished):
        return None
    views = await plug_live._live_views(session, printer.id)
    view = views[0] if views else None
    if view is None or view.connection != "online":
        return None
    if view.state in ("printing", "paused"):
        return None
    temperatures = hotend_temperatures(view)
    if not temperatures or max(temperatures) >= meter.auto_off_below_c:
        return None
    if (await ha.state(meter.switch_entity)).get("state") != "on":
        return None
    what = "print" if job.state == "completed" else f"{job.state} print"
    note = (
        f"Power off after {what} ({job.filename}, hotend "
        f"{max(temperatures):.0f} °C, {meter.switch_entity})"
    )
    await plug_live.switch(session, printer, "off", None, note)
    return note


async def sweep(session: AsyncSession) -> int:
    ha = await homeassistant.client(session)
    if ha is None:
        return 0
    printers = (
        await session.exec(
            select(Printer).where(
                col(Printer.is_active), col(Printer.energy_meter).is_not(None)
            )
        )
    ).all()
    switched = 0
    for printer in printers:
        try:
            if await check_printer(session, printer, ha):
                switched += 1
        except DomainError as exc:
            logger.warning(
                "Automatic switch-off of %s failed: %s", printer.name, exc.detail
            )
    return switched


class AutoPowerOff:
    """Background loop of the API process."""

    def __init__(self, sessions: SessionFactory):
        self.sessions = sessions
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while True:
            await asyncio.sleep(INTERVAL_SECONDS)
            try:
                async with self.sessions() as session:
                    await sweep(session)
            except Exception as exc:
                logger.warning(
                    "Automatic switch-off check failed (%s)", type(exc).__name__
                )

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

"""Raise `printers.offline` when a printer drops out in the middle of a print.

Every minute the API process reads the live overview. A printer that was last
seen online and printing (or paused) and has been offline or stale for
OFFLINE_AFTER is reported once; it is reported again only after it came back
online. Printers that go offline while idle (switched off, auto power-off) are
not reported. State is kept in memory, so a printer already offline when the
process starts is not reported.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 60
OFFLINE_AFTER = timedelta(minutes=5)
ACTIVE = ("printing", "paused")


class OfflineWatch:
    def __init__(self, sessions: Callable[[], AsyncSession]):
        self.sessions = sessions
        self.task: asyncio.Task[None] | None = None
        # Printer id -> file of the print last seen online.
        self.active: dict[uuid.UUID, str | None] = {}
        self.lost_since: dict[uuid.UUID, datetime] = {}

    async def sweep(self, session: AsyncSession, now: datetime | None = None) -> int:
        # Imported here: the dashboard module imports schemas, which import costs.
        from app.modules.printers.dashboard.overview import overview

        now = now or get_datetime_utc()
        reported = 0
        for view in (await overview(session, 0, 1000, None, None, True)).data:
            if view.connection == "online":
                self.lost_since.pop(view.id, None)
                if view.state in ACTIVE:
                    self.active[view.id] = view.filename
                else:
                    self.active.pop(view.id, None)
                continue
            if view.connection not in ("offline", "stale"):
                continue
            if view.id not in self.active:
                continue
            since = self.lost_since.setdefault(view.id, now)
            if now - since < OFFLINE_AFTER:
                continue
            filename = self.active.pop(view.id)
            self.lost_since.pop(view.id, None)
            await domain_events.publish(
                session,
                "printers.offline",
                domain_events.PrinterOperation(
                    printer_id=view.id,
                    printer_name=view.name,
                    group=view.group,
                    action="offline",
                    note=f"No connection for {int(OFFLINE_AFTER.total_seconds() // 60)} "
                    f"minutes during a print{f' ({filename})' if filename else ''}",
                ),
            )
            reported += 1
        return reported

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while True:
            await asyncio.sleep(INTERVAL_SECONDS)
            try:
                async with self.sessions() as session:
                    await self.sweep(session)
            except Exception as exc:
                logger.warning("Offline check failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

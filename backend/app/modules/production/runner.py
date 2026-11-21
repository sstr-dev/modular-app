"""Background dispatching: follows print events and fills idle printers.

Runs in each API process. Reserving a printer is a database transaction, so
concurrent runners cannot double-book a printer; at worst one attempt is refused.
"""

import asyncio
import contextlib
import logging

from app.core.database import SessionFactory
from app.core.domain_events import PRINT_EVENTS, PrintEvent
from app.core.event_bus import EventBus, EventScope
from app.core.exceptions import DomainError
from app.modules.printers.dashboard.overview import overview
from app.modules.production import service

logger = logging.getLogger(__name__)

SWEEP_SECONDS = 60
CLOSE_GRACE_SECONDS = 5
TRIGGERS = (
    "printers.released",
    "printers.recommissioned",
    "printers.material_changed",
    "production.print_confirmed",
)


class ProductionRunner:
    def __init__(self, bus: EventBus, sessions: SessionFactory) -> None:
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        self.lock = asyncio.Lock()
        self.tasks: set[asyncio.Task[int]] = set()
        self.loop: asyncio.Task[None] | None = None
        # Set when a trigger arrives during a run; that run then repeats once.
        self.again = False
        for name in PRINT_EVENTS:
            if name in {
                "printers.print_started",
                "printers.print_completed",
                "printers.print_failed",
                "printers.print_cancelled",
            }:
                self.scope.subscribe(name, self.on_print)
        for name in TRIGGERS:
            self.scope.subscribe(name, self.on_trigger)

    def start(self) -> None:
        self.loop = asyncio.create_task(self._sweep(), name="production-sweep")

    async def on_print(
        self, name: str, data: PrintEvent, _caller: str | None = None
    ) -> None:
        try:
            async with self.sessions() as session:
                await service.on_print_event(session, name, data)
        except Exception as exc:
            logger.error("Production tracking failed (%s)", type(exc).__name__)

    async def on_trigger(
        self, _name: str, _data: object, _caller: str | None = None
    ) -> None:
        self.trigger()

    def trigger(self) -> None:
        task = asyncio.create_task(self.run(), name="production-dispatch")
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def run(self) -> int:
        """Dispatch to every idle, eligible printer; returns the number started."""
        if self.lock.locked():
            self.again = True
            return 0
        async with self.lock:
            self.again = False
            async with self.sessions() as session:
                if not await service.has_automatic_projects(session):
                    return 0
                board = await overview(session, 0, 1000, None, None, False)
                live = {view.id: view for view in board.data}
                plan = await service.plan(session, live)
            results = await asyncio.gather(
                *(
                    service.dispatch(
                        self.sessions,
                        part_id,
                        printer_id,
                        None,
                        None,
                        automatic=True,
                    )
                    for part_id, printer_id in plan
                ),
                return_exceptions=True,
            )
        started = 0
        for result in results:
            if isinstance(result, BaseException):
                detail = (
                    result.detail
                    if isinstance(result, DomainError)
                    else type(result).__name__
                )
                logger.warning("Automatic dispatch failed: %s", detail)
            else:
                started += 1
        if self.again:
            self.trigger()
        return started

    async def _sweep(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            try:
                await self.run()
            except Exception as exc:
                logger.error("Production sweep failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        """Stop the sweep, let running passes finish briefly, then cancel.

        Cancelling a pass mid-query can leave a database connection open, which
        locks SQLite; most passes end within milliseconds.
        """
        self.scope.close()
        if self.loop:
            self.loop.cancel()
        if self.tasks:
            await asyncio.wait(set(self.tasks), timeout=CLOSE_GRACE_SECONDS)
        tasks = [*self.tasks, *([self.loop] if self.loop else [])]
        for task in tasks:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks, return_exceptions=True)

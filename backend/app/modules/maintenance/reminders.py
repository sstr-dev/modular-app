"""Hourly check for due maintenance (background loop of the API process).

Each due period sends `printers.maintenance_due` or `assets.maintenance_due`
once: the time is stored in `due_notified_at` before the event goes out
(restart-safe), and marking the task done or changing it clears it. Printer
tasks with `hold_when_due` also hold the printer at that moment, unless it is
already held.
"""

import asyncio
import contextlib
import logging
from datetime import datetime
from typing import Any

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import SessionFactory, commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.assets.models import Asset
from app.modules.maintenance.models import MaintenanceTask
from app.modules.maintenance.service import active_subject, with_state
from app.modules.printers import printer_log
from app.modules.printers.models import Printer

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 3600


async def _printer_due(
    session: AsyncSession,
    task: MaintenanceTask,
    printer: Printer,
    state: dict[str, Any],
) -> None:
    held = False
    if task.hold_when_due and not printer.is_held:
        try:
            await printer_log.change_operation(
                session, printer.id, "hold", None, f"Maintenance due: {task.name}"
            )
            held = True
        except DomainError:
            # Held or decommissioned in the meantime.
            pass
    await domain_events.publish(
        session,
        "printers.maintenance_due",
        domain_events.MaintenanceDue(
            printer_id=printer.id,
            printer_name=printer.name,
            group=printer.group,
            task_id=task.id,
            task_name=task.name,
            hours_used=state["hours_used"],
            interval_hours=task.interval_hours,
            days_elapsed=state["days_elapsed"],
            interval_days=task.interval_days,
            held=held,
        ),
        caller="maintenance",
    )


async def sweep(session: AsyncSession, now: datetime | None = None) -> int:
    """Notify (and hold) for newly due tasks; returns how many became due."""
    now = now or get_datetime_utc()
    rows = (
        await session.exec(
            select(MaintenanceTask, Printer, Asset)
            .outerjoin(Printer, col(Printer.id) == col(MaintenanceTask.printer_id))
            .outerjoin(Asset, col(Asset.id) == col(MaintenanceTask.asset_id))
            .where(col(MaintenanceTask.due_notified_at).is_(None), active_subject())
        )
    ).all()
    tasks = [task for task, _, _ in rows]
    states = await with_state(session, tasks, now)
    due = [
        (task, printer, asset, state)
        for (task, printer, asset), state in zip(rows, states, strict=True)
        if state["status"] == "due"
    ]
    # Mark first, then notify: a crash never repeats a sent reminder.
    for task, *_ in due:
        task.due_notified_at = now
        session.add(task)
    await commit(session)
    for task, printer, asset, state in due:
        if printer is not None:
            await _printer_due(session, task, printer, state)
        elif asset is not None:
            await domain_events.publish(
                session,
                "assets.maintenance_due",
                domain_events.AssetReminder(
                    subject_id=asset.id,
                    title=asset.name,
                    detail=f"Maintenance due: {task.name}",
                    due_date=state["due_at"].date() if state["due_at"] else None,
                ),
                caller="maintenance",
            )
    return len(due)


class MaintenanceReminders:
    """Hourly background loop of the API process."""

    def __init__(self, sessions: SessionFactory):
        self.sessions = sessions
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while True:
            try:
                async with self.sessions() as session:
                    await sweep(session)
            except Exception as exc:
                logger.warning(
                    "Maintenance reminder check failed (%s)", type(exc).__name__
                )
            await asyncio.sleep(INTERVAL_SECONDS)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task

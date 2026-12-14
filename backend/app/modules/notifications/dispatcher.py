"""Sends selected domain events through the configured notification channels.

Runs in the API process (where print tracking emits events). Delivery happens
in background tasks so slow services never delay event processing; failures
are logged only.
"""

import asyncio
import logging
from typing import Any, get_args

from app.core import domain_events
from app.core.database import SessionFactory
from app.core.event_bus import EventBus, EventScope
from app.modules.notifications import channels
from app.modules.notifications.settings import (
    EVENT_LABELS,
    NotifyEvent,
    notification_config,
)

logger = logging.getLogger(__name__)

EVENTS: tuple[str, ...] = get_args(NotifyEvent)
URGENT = {"printers.print_failed", "printers.offline", "production.dispatch_failed"}


def _duration(seconds: float | None) -> str | None:
    if not seconds:
        return None
    minutes = int(seconds // 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def notice_for(event: str, data: Any) -> channels.Notice:
    """Title and text for an event; generic for events without a template."""
    label = EVENT_LABELS.get(event, event)
    if isinstance(data, domain_events.PrintEvent):
        details = [
            data.filename,
            _duration(data.print_duration),
            data.message,
        ]
        return channels.Notice(
            title=f"{data.printer_name}: {label.lower()}",
            message="\n".join(item for item in details if item),
            urgent=event in URGENT,
        )
    if isinstance(data, domain_events.SpoolLow):
        tool = f" (T{data.tool})" if data.tool else ""
        return channels.Notice(
            title=f"{data.printer_name}: spool low{tool}",
            message=f"#{data.spool_id} {data.spool_name}: {data.remaining_g:.0f} g "
            f"left (threshold {data.threshold_g:.0f} g)",
        )
    if isinstance(data, domain_events.MaintenanceDue):
        used = []
        if data.interval_hours:
            used.append(f"{data.hours_used:g} of {data.interval_hours:g} print hours")
        if data.interval_days:
            used.append(f"{data.days_elapsed:.0f} of {data.interval_days} days")
        lines = [data.task_name, ", ".join(used)]
        if data.held:
            lines.append("Printer held until released.")
        return channels.Notice(
            title=f"{data.printer_name}: maintenance due",
            message="\n".join(line for line in lines if line),
        )
    if isinstance(data, domain_events.AssetReminder):
        due = f"Due {data.due_date.isoformat()}" if data.due_date else None
        return channels.Notice(
            title=f"{label}: {data.title}",
            message="\n".join(item for item in (data.detail, due) if item),
        )
    if isinstance(data, domain_events.ProductionEvent):
        details = [
            data.part_name,
            data.printer_name,
            data.filename,
            f"{data.completed_qty}/{data.target_qty}"
            if data.target_qty is not None and data.completed_qty is not None
            else None,
            data.error,
        ]
        return channels.Notice(
            title=f"{data.project_name}: {label.lower()}",
            message="\n".join(str(item) for item in details if item),
            urgent=event in URGENT,
        )
    if isinstance(data, domain_events.PrinterOperation):
        return channels.Notice(
            title=f"{data.printer_name}: {label.lower()}",
            message=data.note or label,
            urgent=event in URGENT,
        )
    return channels.Notice(title=label, message=label)


class NotificationDispatcher:
    def __init__(self, bus: EventBus, sessions: SessionFactory):
        self.sessions = sessions
        self.tasks: set[asyncio.Task[dict[str, str | None]]] = set()
        self.scope: EventScope = bus.scope()
        for name in EVENTS:
            self.scope.subscribe(name, self.receive)

    async def receive(self, event: str, data: Any, _caller: Any = None) -> None:
        try:
            async with self.sessions() as session:
                config = await notification_config(session)
        except Exception as exc:
            logger.warning("Notification settings unavailable (%s)", type(exc).__name__)
            return
        if event not in config.events or not config.channels:
            return
        task = asyncio.create_task(
            channels.deliver(config, notice_for(event, data), list(config.channels))
        )
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def close(self) -> None:
        self.scope.close()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

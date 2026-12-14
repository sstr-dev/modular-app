"""Operational state (decommission, hold, ...) and the printer log.

Every entry is persisted first and then published as a domain event
(`LOG_EVENTS`), which notifications and job rules subscribe to.
"""

import uuid
from typing import Any

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.printers.models import Printer, PrinterLogEntry
from app.modules.printers.service import get_printer, notify_dashboard, paged

OPERATIONS = {
    "decommission": ("printers.decommissioned", {"is_active": False, "is_held": False}),
    "recommission": ("printers.recommissioned", {"is_active": True, "is_held": False}),
    "hold": ("printers.held", {"is_held": True}),
    "release": ("printers.released", {"is_held": False}),
}
LOG_EVENTS = {
    **{action: event for action, (event, _) in OPERATIONS.items()},
    "note": "printers.note_added",
    "command": "printers.command_sent",
    "material": "printers.material_changed",
    "power_off": "printers.powered_off",
    "maintenance": "printers.maintenance_done",
}


async def record_operation(
    session: AsyncSession,
    printer: Printer,
    kind: str,
    actor: str | None,
    note: str | None,
) -> PrinterLogEntry:
    """Persist a log entry, commit, then publish its domain event."""
    entry = PrinterLogEntry(
        printer_id=printer.id, kind=kind, note=note or "", actor=actor
    )
    session.add(entry)
    await commit(session)
    await session.refresh(entry)
    await domain_events.publish(
        session,
        LOG_EVENTS[kind],
        domain_events.PrinterOperation(
            printer_id=printer.id,
            printer_name=printer.name,
            group=printer.group,
            action=kind,
            actor=actor,
            note=note or None,
        ),
        caller="printers",
    )
    return entry


async def change_operation(
    session: AsyncSession,
    printer_id: uuid.UUID,
    action: str,
    actor: str | None,
    note: str | None,
) -> Printer:
    """Decommission, recommission, hold or release without bumping the version."""
    printer = await get_printer(session, printer_id)
    _, values = OPERATIONS[action]
    if action == "decommission" and not printer.is_active:
        raise DomainError(status_code=409, detail="Printer is already decommissioned")
    if action == "recommission" and printer.is_active:
        raise DomainError(status_code=409, detail="Printer is already active")
    if action in {"hold", "release"} and not printer.is_active:
        raise DomainError(status_code=409, detail="Printer is decommissioned")
    if action == "hold" and printer.is_held:
        raise DomainError(status_code=409, detail="Printer is already held")
    if action == "release" and not printer.is_held:
        raise DomainError(status_code=409, detail="Printer is not held")
    for name, value in values.items():
        setattr(printer, name, value)
    if action == "decommission":
        printer.decommissioned_at = get_datetime_utc()
        printer.decommission_note = note or None
    elif action == "recommission":
        printer.decommissioned_at = None
        printer.decommission_note = None
    session.add(printer)
    await record_operation(session, printer, action, actor, note)
    await session.refresh(printer)
    await notify_dashboard()
    return printer


async def add_note(
    session: AsyncSession, printer_id: uuid.UUID, note: str, actor: str | None
) -> PrinterLogEntry:
    printer = await get_printer(session, printer_id)
    return await record_operation(session, printer, "note", actor, note)


async def list_log(
    session: AsyncSession, printer_id: uuid.UUID, skip: int, limit: int
) -> dict[str, Any]:
    await get_printer(session, printer_id)
    query = select(PrinterLogEntry).where(PrinterLogEntry.printer_id == printer_id)
    return await paged(
        session,
        query,
        (col(PrinterLogEntry.created_at).desc(), col(PrinterLogEntry.id)),
        skip,
        limit,
    )

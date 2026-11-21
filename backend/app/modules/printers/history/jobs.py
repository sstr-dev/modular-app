"""Recorded prints: per printer and across all printers with totals."""

import uuid
from datetime import datetime
from typing import Any

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.printers.models import Printer, PrintJob
from app.modules.printers.service import get_printer, paged


async def list_print_jobs(
    session: AsyncSession, printer_id: uuid.UUID, skip: int, limit: int
) -> dict[str, Any]:
    await get_printer(session, printer_id)
    query = select(PrintJob).where(PrintJob.printer_id == printer_id)
    return await paged(
        session,
        query,
        (col(PrintJob.started_at).desc(), col(PrintJob.id)),
        skip,
        limit,
    )


async def filtered_jobs(
    session: AsyncSession,
    *,
    printer_id: uuid.UUID | None = None,
    group: str | None = None,
    state: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[tuple[PrintJob, str]]:
    """Recorded prints with their printer name, newest first."""
    query = select(PrintJob, Printer.name).join(
        Printer, col(Printer.id) == col(PrintJob.printer_id)
    )
    if printer_id is not None:
        query = query.where(PrintJob.printer_id == printer_id)
    if group:
        query = query.where(Printer.group == group)
    if state:
        query = query.where(PrintJob.state == state)
    if search:
        query = query.where(func.lower(PrintJob.filename).like(f"%{search.lower()}%"))
    if since is not None:
        query = query.where(col(PrintJob.started_at) >= since)
    if until is not None:
        query = query.where(col(PrintJob.started_at) < until)
    return list(
        (
            await session.exec(
                query.order_by(col(PrintJob.started_at).desc(), col(PrintJob.id))
            )
        ).all()
    )


async def list_all_jobs(
    session: AsyncSession,
    skip: int,
    limit: int,
    *,
    printer_id: uuid.UUID | None = None,
    group: str | None = None,
    state: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict[str, Any]:
    """Recorded prints of all printers, newest first, with totals of the filter.

    Totals cover every matching print (not only the page); costs and energy
    come from the stored cost snapshots.
    """
    rows = await filtered_jobs(
        session,
        printer_id=printer_id,
        group=group,
        state=state,
        search=search,
        since=since,
        until=until,
    )
    totals: dict[str, Any] = {
        "prints": len(rows),
        "completed": 0,
        "failed": 0,
        "hours": 0.0,
        "material_g": 0.0,
        "energy_kwh": 0.0,
        "cost": 0.0,
        "currency": None,
        "without_cost": 0,
    }
    for job, _name in rows:
        if job.state == "completed":
            totals["completed"] += 1
        elif job.state in {"failed", "interrupted"}:
            totals["failed"] += 1
        totals["hours"] += (job.print_duration or 0) / 3600
        cost = job.cost or {}
        if not isinstance(cost.get("total"), int | float):
            totals["without_cost"] += 1
            continue
        totals["cost"] += cost["total"]
        totals["material_g"] += cost.get("material_g") or 0
        totals["energy_kwh"] += cost.get("energy_kwh") or 0
        totals["currency"] = totals["currency"] or cost.get("currency")
    for key in ("hours", "material_g", "energy_kwh", "cost"):
        totals[key] = round(totals[key], 4)
    page = rows[skip : skip + limit]
    return {
        "data": [{**job.model_dump(), "printer_name": name} for job, name in page],
        "count": len(rows),
        "totals": totals,
    }

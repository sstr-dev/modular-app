"""CSV import of finished prints into recorded prints (superusers).

For printers without a native job history (OctoPrint, PrusaLink) and for
migrating from other tools. The print-jobs CSV export can be imported again:
its `id` keeps the record identity, so re-importing skips existing rows.

Rows that match a recorded print (same id, or same printer, file name and start
within MATCH_WINDOW) are skipped. Imported prints are stored closed with their
cost; filament is never booked to the spool inventory.
"""

import uuid
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.modules.printers.history.printer_import import (
    CLOSED_STATES,
    MATCH_WINDOW,
    _name,
)
from app.modules.printers.importer import parse_rows
from app.modules.printers.inventory.usage import FilamentUsage, find_file, plan_usage
from app.modules.printers.models import Printer, PrintJob
from app.modules.printers.power import costs
from app.modules.printers.schemas import ImportResult, ImportRow

ALIASES = {
    "printer_name": "printer",
    "file": "filename",
    "start": "started_at",
    "started": "started_at",
    "end": "finished_at",
    "finished": "finished_at",
    "status": "state",
    "duration_s": "print_duration",
    "print_seconds": "print_duration",
    "filament_used_mm": "filament_mm",
    "filament_g": "material_g",
    "weight_g": "material_g",
}
MAX_ROWS = 10_000
STATE_ALIASES = {
    "complete": "completed",
    "success": "completed",
    "finished": "completed",
    "canceled": "cancelled",
    "error": "failed",
}


class RowError(ValueError):
    pass


def _time(value: str, column: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise RowError(f"{column}: not an ISO date and time") from None
    # Without an offset the time is taken as UTC.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _number(values: dict[str, str], column: str) -> float | None:
    raw = values.get(column, "").replace(",", ".")
    if not raw:
        return None
    try:
        number = float(raw)
    except ValueError:
        raise RowError(f"{column}: not a number") from None
    if number < 0:
        raise RowError(f"{column}: must not be negative")
    return number


def _printer(values: dict[str, str], printers: dict[str, Printer]) -> Printer:
    key = values.get("printer_id") or values.get("printer", "")
    printer = printers.get(key.lower())
    if printer is None:
        raise RowError(f"Unknown printer: {key}" if key else "printer is required")
    return printer


def _job(values: dict[str, str], printer: Printer) -> PrintJob:
    filename = values.get("filename", "")
    if not filename:
        raise RowError("filename is required")
    if not values.get("started_at"):
        raise RowError("started_at is required")
    started = _time(values["started_at"], "started_at")
    state = values.get("state", "").lower() or "completed"
    state = STATE_ALIASES.get(state, state)
    if state not in CLOSED_STATES:
        raise RowError(f"state: use one of {', '.join(sorted(CLOSED_STATES))}")
    duration = _number(values, "print_duration")
    hours = _number(values, "print_hours")
    if duration is None and hours is not None:
        duration = hours * 3600
    finished = (
        _time(values["finished_at"], "finished_at")
        if values.get("finished_at")
        else started + timedelta(seconds=duration or 0)
    )
    if finished < started:
        raise RowError("finished_at is before started_at")
    if duration is None:
        duration = (finished - started).total_seconds()
    job_id = None
    if values.get("id"):
        try:
            job_id = uuid.UUID(values["id"])
        except ValueError:
            raise RowError("id: not a UUID") from None
    job = PrintJob(
        printer_id=printer.id,
        filename=filename[:255],
        state=state,
        progress=1.0 if state == "completed" else None,
        print_duration=duration,
        filament_used_mm=_number(values, "filament_mm"),
        energy_kwh=_number(values, "energy_kwh"),
        message=values.get("message") or None,
        started_at=started,
        finished_at=finished,
        last_observed_at=finished,
        # Never booked to the spool inventory.
        usage_recorded_at=get_datetime_utc(),
    )
    if job_id is not None:
        job.id = job_id
    return job


async def import_history_csv(
    session: AsyncSession, content: bytes, dry_run: bool
) -> ImportResult:
    rows = parse_rows(content, required="filename", aliases=ALIASES, max_rows=MAX_ROWS)
    printers: dict[str, Printer] = {}
    for printer in (await session.exec(select(Printer))).all():
        printers[printer.name.lower()] = printer
        printers[str(printer.id)] = printer
    recorded = (await session.exec(select(PrintJob))).all()
    ids = {job.id for job in recorded}
    seen: dict[tuple[uuid.UUID, str], list[datetime]] = {}
    for job in recorded:
        seen.setdefault((job.printer_id, _name(job.filename)), []).append(
            _aware(job.started_at)
        )
    result = ImportResult(dry_run=dry_run, created=0, rows=[])
    new: list[tuple[PrintJob, Printer, dict[str, str]]] = []
    for number, values in rows:
        name = values.get("filename") or None
        try:
            printer = _printer(values, printers)
            job = _job(values, printer)
        except (RowError, ValidationError) as exc:
            result.rows.append(
                ImportRow(row=number, name=name, status="invalid", error=str(exc))
            )
            continue
        starts = seen.setdefault((printer.id, _name(job.filename)), [])
        if job.id in ids or any(
            abs(start - job.started_at) <= MATCH_WINDOW for start in starts
        ):
            result.rows.append(ImportRow(row=number, name=name, status="exists"))
            continue
        ids.add(job.id)
        starts.append(job.started_at)
        new.append((job, printer, values))
        result.rows.append(
            ImportRow(row=number, name=name, status="ready" if dry_run else "created")
        )
    if dry_run or not new:
        return result
    context = await costs.load_context(session)
    for job, printer, values in new:
        grams = _number(values, "material_g")
        if grams is not None or job.filament_used_mm is not None:
            usage = [
                FilamentUsage(
                    tool=0,
                    material=values.get("material") or printer.loaded_material,
                    used_mm=job.filament_used_mm,
                    used_g=grams,
                )
            ]
        else:
            usage = plan_usage(job, printer, await find_file(session, job.filename))
        job.filament_usage = [entry.model_dump(mode="json") for entry in usage]
        job.cost = costs.job_cost(context, job, printer).model_dump(mode="json")
        session.add(job)
    result.created = len(new)
    await commit(session)
    return result


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)

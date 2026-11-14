"""Import a printer's own job history (Moonraker) into recorded prints.

Prints the backend already recorded live are matched by file name and start
time and only linked to their history entry. New prints are stored closed,
with their cost; their filament usage is planned but never booked to the spool
inventory, since the spool assignment at the time is unknown and the inventory
may already contain it. Energy is measured for recent prints only, within Home
Assistant's default recorder retention.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.schemas import Schema
from app.modules.printers import control, printer_log
from app.modules.printers.inventory.usage import find_file, plan_usage
from app.modules.printers.models import Printer, PrintJob
from app.modules.printers.power import costs, energy
from app.modules.printers.wire import PrinterHistoryRequest, PrinterJob

logger = logging.getLogger(__name__)

PAGE_SIZE = 50
MAX_PAGES = 40
MATCH_WINDOW = timedelta(minutes=2)
MEASURE_WITHIN = timedelta(days=10)
CLOSED_STATES = {"completed", "cancelled", "failed", "interrupted"}


class HistoryImportResult(Schema):
    imported: int = 0
    # Already recorded live; linked to the history entry.
    matched: int = 0
    # Imported before.
    existing: int = 0
    # Running or without start time.
    skipped: int = 0
    measured: int = 0
    # More history than MAX_PAGES pages; import again for older prints.
    truncated: bool = False


def _name(filename: str) -> str:
    return PurePosixPath(filename.replace("\\", "/")).name.lower()


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def fetch_history(
    factory: Callable[[], AsyncSession], printer_id: uuid.UUID
) -> tuple[list[PrinterJob], bool]:
    jobs: list[PrinterJob] = []
    for _ in range(MAX_PAGES):
        page = await control.load_history(
            factory,
            printer_id,
            PrinterHistoryRequest(skip=len(jobs), limit=PAGE_SIZE),
        )
        jobs.extend(page.data)
        if not page.has_more or not page.data:
            return jobs, False
    return jobs, True


async def import_history(
    factory: Callable[[], AsyncSession], printer_id: uuid.UUID, actor: str | None
) -> HistoryImportResult:
    async with factory() as session:
        if await session.get(Printer, printer_id) is None:
            raise DomainError(status_code=404, detail="Printer not found")
    history, truncated = await fetch_history(factory, printer_id)
    result = HistoryImportResult(truncated=truncated)
    now = get_datetime_utc()
    async with factory() as session:
        printer = await session.get(Printer, printer_id)
        if printer is None:
            raise DomainError(status_code=404, detail="Printer not found")
        recorded = (
            await session.exec(
                select(PrintJob).where(PrintJob.printer_id == printer_id)
            )
        ).all()
        known = {job.source_job_id for job in recorded if job.source_job_id}
        unlinked = [job for job in recorded if job.source_job_id is None]
        new: list[PrintJob] = []
        for item in history:
            started, finished = _time(item.started_at), _time(item.finished_at)
            if item.state not in CLOSED_STATES or started is None:
                result.skipped += 1
                continue
            if item.id in known:
                result.existing += 1
                continue
            known.add(item.id)
            match = next(
                (
                    job
                    for job in unlinked
                    if _name(job.filename) == _name(item.filename)
                    and abs(energy._aware(job.started_at) - started) <= MATCH_WINDOW
                ),
                None,
            )
            if match is not None:
                unlinked.remove(match)
                match.source_job_id = item.id
                session.add(match)
                result.matched += 1
                continue
            finished = finished or (
                started
                + timedelta(seconds=item.total_duration or item.print_duration or 0)
            )
            job = PrintJob(
                printer_id=printer_id,
                source_job_id=item.id,
                filename=item.filename,
                state=item.state,
                progress=1.0 if item.state == "completed" else None,
                print_duration=item.print_duration,
                filament_used_mm=item.filament_used_mm,
                started_at=started,
                finished_at=finished,
                last_observed_at=finished,
                # Never booked to the spool inventory.
                usage_recorded_at=now,
            )
            job.filament_usage = [
                entry.model_dump(mode="json")
                for entry in plan_usage(
                    job, printer, await find_file(session, job.filename)
                )
            ]
            session.add(job)
            new.append(job)
        result.imported = len(new)
        await commit(session)

        context = await costs.load_context(session)
        for job in new:
            if (
                job.finished_at
                and now - energy._aware(job.finished_at) <= MEASURE_WITHIN
            ):
                if await energy.measure_job(session, job, printer):
                    result.measured += 1
            try:
                job.cost = costs.job_cost(context, job, printer).model_dump(mode="json")
            except Exception as exc:
                logger.warning("Print cost calculation failed (%s)", type(exc).__name__)
            session.add(job)
        await commit(session)
        if result.imported or result.matched:
            await printer_log.record_operation(
                session,
                printer,
                "command",
                actor,
                f"Imported job history: {result.imported} new, {result.matched} matched",
            )
    return result

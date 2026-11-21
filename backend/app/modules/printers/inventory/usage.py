"""Per-tool filament usage of recorded prints, booked to inventory spools.

When a print closes, its usage is planned per tool:

- From the slicer values per tool (e.g. 8 tools on a Prusa INDX): the printed
  file's metadata reported by the agent (`.bgcode` on PrusaLink), else the
  uploaded print file with the same name. A measured total from the printer
  scales the plan; otherwise completed prints count fully and others by progress.
- Without a file, a measured total (Moonraker) is assigned to tool 0 on
  single-tool printers; multi-tool printers then have no usable split.

Each tool's share is booked to the spool assigned to that tool. Tools map 1:1
to slicer tools; remapping tools on the printer (Prusa tool mapping) is not
visible to the app. Usage is evaluated once per print (`usage_recorded_at`).

Failed bookings stay pending and are retried in the background with backoff
(`PendingUsageRetry`). Each booking carries a marker (`booking_marker`) in its
note: when a failed request may still have reached the inventory, the retry
first asks the inventory whether the marker is there (FilaMan), so nothing is
booked twice. Inventories that cannot answer (Spoolman) need a manual retry.
"""

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any

from pydantic import BaseModel
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import SessionFactory, commit
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus, EventData, EventScope
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers import inventory
from app.modules.printers.inventory import stock
from app.modules.printers.inventory.base import LABELS, InventoryError, Spool
from app.modules.printers.models import Printer, PrinterLogEntry, PrintFile, PrintJob
from app.modules.printers.power import costs, energy

logger = logging.getLogger(__name__)
USAGE_EVENTS = (
    "printers.print_completed",
    "printers.print_failed",
    "printers.print_cancelled",
)


class FilamentUsage(BaseModel):
    """One tool's share of a print; stored in PrintJob.filament_usage."""

    model_config = STRICT_RESPONSE_SCHEMA
    tool: int
    material: str | None = None
    color: str | None = None
    used_mm: float | None = None
    used_g: float | None = None
    spool_provider: str | None = None
    spool_id: int | None = None
    # Filament profile of the tool at print end; prices the material cost.
    profile_id: uuid.UUID | None = None
    reported: bool = False
    error: str | None = None
    # Failed booking handled outside the app (no retry, not pending).
    dismissed: bool = False
    # Spool price per kg at print end (spool price / net weight); wins over
    # the profile price in the cost.
    price_per_kg: float | None = None
    # Booking attempts, the last one, and whether its request may still have
    # reached the inventory (then retries check for the marker first).
    attempts: int = 0
    last_attempt_at: datetime | None = None
    uncertain: bool = False
    # Background retries (off for restored backups and after the last attempt).
    auto_retry: bool = True


class PendingUsage(BaseModel):
    """A tool's usage whose booking failed and is neither retried nor dismissed."""

    model_config = STRICT_RESPONSE_SCHEMA
    job_id: uuid.UUID
    printer_id: uuid.UUID
    printer_name: str
    filename: str
    finished_at: datetime | None = None
    tool: int
    spool_provider: str | None = None
    spool_id: int | None = None
    used_mm: float | None = None
    used_g: float | None = None
    error: str
    attempts: int = 0
    last_attempt_at: datetime | None = None
    uncertain: bool = False
    # Next background retry; None when only a manual retry is possible.
    next_retry_at: datetime | None = None


# Recent recorded prints scanned for failed bookings.
PENDING_SCAN_LIMIT = 500
# Background retries: prints of the last days, backoff 5 min doubling to 6 h.
RETRY_INTERVAL_SECONDS = 300
RETRY_MAX_AGE = timedelta(days=7)
RETRY_MAX_ATTEMPTS = 10
RETRY_FIRST_DELAY = timedelta(minutes=5)
RETRY_MAX_DELAY = timedelta(hours=6)


def booking_marker(job_id: uuid.UUID, tool: int) -> str:
    """Unique reference of one tool's booking, written into the booking note."""
    return f"[modular-app {job_id} T{tool}]"


def retry_delay(attempts: int) -> timedelta:
    delay: timedelta = RETRY_FIRST_DELAY * (2 ** min(max(0, attempts - 1), 16))
    return min(delay, RETRY_MAX_DELAY)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def next_retry(entry: FilamentUsage, finished_at: datetime | None) -> datetime | None:
    """When the background loop retries the entry; None for manual only."""
    if not entry.auto_retry or entry.attempts >= RETRY_MAX_ATTEMPTS:
        return None
    if entry.uncertain and entry.spool_provider == "spoolman":
        return None  # Spoolman cannot tell whether the booking arrived
    if finished_at is not None and get_datetime_utc() - _aware(finished_at) > (
        RETRY_MAX_AGE
    ):
        return None
    if entry.last_attempt_at is None:
        return get_datetime_utc()
    return _aware(entry.last_attempt_at) + retry_delay(entry.attempts)


def spool_price_per_kg(spool: Spool) -> float | None:
    if spool.price is None or not spool.initial_weight:
        return None
    return round(spool.price * 1000 / spool.initial_weight, 4)


class UncertainBooking(DomainError):
    """A previous attempt may have arrived and the inventory cannot tell."""

    def __init__(self, label: str):
        super().__init__(
            status_code=409,
            detail=f"The last attempt may have reached {label}, which cannot "
            "tell whether it booked it: check the spool there, then retry anyway "
            "or dismiss",
        )


async def book(
    session: AsyncSession,
    provider: str,
    job: PrintJob,
    printer_name: str,
    entry: FilamentUsage,
    force: bool = False,
) -> bool:
    """Book one entry; True when booked now, False when already in the
    inventory (marker found). Raises DomainError with the entry updated.

    Retries of an uncertain attempt check for the marker first; inventories
    that cannot check raise `UncertainBooking` unless `force`.
    """
    assert entry.spool_id is not None
    client = inventory.provider(provider, session)
    marker = booking_marker(job.id, entry.tool)
    if entry.uncertain:
        found = await client.booked(entry.spool_id, marker)
        if found:
            entry.reported, entry.error, entry.uncertain = True, None, False
            return False
        if found is None and not force:
            raise UncertainBooking(LABELS[provider])
    entry.attempts += 1
    entry.last_attempt_at = get_datetime_utc()
    try:
        await client.use(
            entry.spool_id,
            entry.used_mm,
            entry.used_g,
            f"{job.filename} (T{entry.tool}) on {printer_name} {marker}",
        )
    except InventoryError as exc:
        entry.error, entry.uncertain = str(exc.detail), exc.may_have_arrived
        raise
    except DomainError as exc:
        entry.error, entry.uncertain = str(exc.detail), False
        raise
    entry.reported, entry.error, entry.uncertain = True, None, False
    return True


def _positive(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and value > 0 else None


def planned_tools(source: PrintFile | dict[str, Any] | None) -> list[dict[str, Any]]:
    """Slicer usage per tool: the tool list or the totals as tool 0.

    `source` is an uploaded print file or a job's agent-reported file_metadata.
    """
    if source is None:
        return []
    values = source if isinstance(source, dict) else source.model_dump()
    tools = values.get("tools")
    if isinstance(tools, list) and tools:
        return [tool for tool in tools if isinstance(tool, dict)]
    if values.get("filament_used_mm") or values.get("filament_used_g"):
        return [
            {
                "index": 0,
                "filament_type": values.get("filament_type"),
                "color_hex": None,
                "used_mm": values.get("filament_used_mm"),
                "used_g": values.get("filament_used_g"),
            }
        ]
    return []


def plan_usage(
    job: PrintJob, printer: Printer, file: PrintFile | None
) -> list[FilamentUsage]:
    """Usage per tool with the spool assigned to each tool (nothing booked yet).

    The printed file's metadata reported by the agent wins over an uploaded
    file matched by name.
    """
    slots = {tool["index"]: tool for tool in printer.tools}
    planned = planned_tools(job.file_metadata) or planned_tools(file)
    measured = _positive(job.filament_used_mm)
    if planned:
        planned_mm = sum(_positive(tool.get("used_mm")) or 0 for tool in planned)
        if measured and planned_mm:
            factor = measured / planned_mm
        elif job.state == "completed":
            factor = 1.0
        else:
            factor = max(0.0, min(1.0, job.progress or 0.0))
    elif measured and printer.tool_count == 1:
        planned, factor = [{"index": 0, "used_mm": measured}], 1.0
    else:
        return []
    result = []
    for tool in planned:
        index = tool.get("index")
        used_mm = _positive(tool.get("used_mm"))
        used_g = _positive(tool.get("used_g"))
        if not isinstance(index, int) or factor <= 0 or not (used_mm or used_g):
            continue
        slot = slots.get(index, {})
        result.append(
            FilamentUsage(
                tool=index,
                material=slot.get("material") or tool.get("filament_type"),
                color=slot.get("color"),
                used_mm=round(used_mm * factor, 1) if used_mm else None,
                used_g=round(used_g * factor, 2) if used_g else None,
                spool_provider=slot.get("spool_provider"),
                spool_id=slot.get("spool_id"),
                profile_id=slot.get("profile_id"),
            )
        )
    return result


async def _link_profiles(
    session: AsyncSession, provider: str | None, usage: list[FilamentUsage]
) -> None:
    """Profiles for spools assigned before profiles existed (one lookup each)."""
    from app.modules.printers.materials.profiles import profile_for_filament

    for entry in usage:
        if (
            entry.profile_id is not None
            or not provider
            or entry.spool_provider != provider
            or entry.spool_id is None
        ):
            continue
        try:
            spool = await inventory.provider(provider, session).get_spool(
                entry.spool_id
            )
        except DomainError:
            continue
        profile = await profile_for_filament(session, provider, spool.filament_id)
        if profile is not None:
            entry.profile_id = profile.id


async def find_file(session: AsyncSession, filename: str) -> PrintFile | None:
    """Most recent uploaded file with the printed file's name."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    if not name:
        return None
    return (
        await session.exec(
            select(PrintFile)
            .where(PrintFile.filename == name)
            .order_by(col(PrintFile.uploaded_at).desc())
            .limit(1)
        )
    ).first()


async def record_usage(
    session: AsyncSession, job_id: uuid.UUID
) -> list[FilamentUsage] | None:
    """Plan a closed print's usage once and book it to the assigned spools.

    Failed bookings keep their error on the entry and in the printer log and
    are retried in the background (see the module docstring).
    """
    job = await session.get(PrintJob, job_id)
    if job is None or job.usage_recorded_at is not None or job.finished_at is None:
        return None
    printer = await session.get(Printer, job.printer_id)
    if printer is None:
        return None
    usage = plan_usage(job, printer, await find_file(session, job.filename))
    provider = await inventory.mode()
    await _link_profiles(session, provider, usage)
    for entry in usage:
        if not provider or entry.spool_provider != provider or entry.spool_id is None:
            continue
        try:
            await book(session, provider, job, printer.name, entry)
        except DomainError as exc:
            session.add(
                PrinterLogEntry(
                    printer_id=printer.id,
                    kind="spool",
                    note=f"Usage of {job.filename} (T{entry.tool}) not booked to "
                    f"{LABELS[provider]} spool #{entry.spool_id}: {exc.detail}",
                )
            )
        try:
            spool = await inventory.provider(provider, session).get_spool(
                entry.spool_id
            )
        except DomainError:
            continue  # price and low-stock check are optional
        entry.price_per_kg = spool_price_per_kg(spool)
        if not entry.reported:
            continue
        try:
            await stock.check_after_use(
                session,
                printer,
                provider,
                spool,
                entry.tool,
                entry.used_mm,
                entry.used_g,
            )
        except DomainError:
            pass  # the low-stock check must not affect booking
    if (
        not usage
        and printer.tool_count > 1
        and _positive(job.filament_used_mm)
        and provider
    ):
        session.add(
            PrinterLogEntry(
                printer_id=printer.id,
                kind="spool",
                note=f"Usage of {job.filename} not booked: per-tool usage unknown "
                "(print .bgcode files via PrusaLink or upload the file to Print "
                "files to split usage by tool)",
            )
        )
    job.filament_usage = [entry.model_dump(mode="json") for entry in usage]
    job.usage_recorded_at = get_datetime_utc()
    # Measured energy first so the cost snapshot uses it.
    await energy.measure_job(session, job, printer)
    await costs.snapshot(session, job, printer)
    session.add(job)
    await commit(session)
    return usage


def _is_pending(entry: FilamentUsage) -> bool:
    return bool(entry.error) and not entry.reported and not entry.dismissed


async def pending_usage(session: AsyncSession) -> list[PendingUsage]:
    """Failed bookings of recent prints, newest first."""
    jobs = (
        await session.exec(
            select(PrintJob)
            .where(col(PrintJob.usage_recorded_at).is_not(None))
            .order_by(col(PrintJob.finished_at).desc())
            .limit(PENDING_SCAN_LIMIT)
        )
    ).all()
    names: dict[uuid.UUID, str] = {}
    result = []
    for job in jobs:
        for raw in job.filament_usage or []:
            entry = FilamentUsage.model_validate(raw)
            if not _is_pending(entry):
                continue
            if job.printer_id not in names:
                printer = await session.get(Printer, job.printer_id)
                names[job.printer_id] = printer.name if printer else "Unknown printer"
            result.append(
                PendingUsage(
                    job_id=job.id,
                    printer_id=job.printer_id,
                    printer_name=names[job.printer_id],
                    filename=job.filename,
                    finished_at=job.finished_at,
                    tool=entry.tool,
                    spool_provider=entry.spool_provider,
                    spool_id=entry.spool_id,
                    used_mm=entry.used_mm,
                    used_g=entry.used_g,
                    error=str(entry.error),
                    attempts=entry.attempts,
                    last_attempt_at=entry.last_attempt_at,
                    uncertain=entry.uncertain,
                    next_retry_at=next_retry(entry, job.finished_at),
                )
            )
    return result


async def _pending_entry(
    session: AsyncSession, job_id: uuid.UUID, tool: int
) -> tuple[PrintJob, list[FilamentUsage], FilamentUsage]:
    job = await session.get(PrintJob, job_id)
    if job is None:
        raise DomainError(status_code=404, detail="Print not found")
    usage = [FilamentUsage.model_validate(raw) for raw in job.filament_usage or []]
    entry = next((item for item in usage if item.tool == tool), None)
    if entry is None:
        raise DomainError(status_code=404, detail="No usage for this tool")
    if not _is_pending(entry):
        raise DomainError(status_code=409, detail="This usage is not pending")
    return job, usage, entry


def _store(job: PrintJob, usage: list[FilamentUsage]) -> None:
    job.filament_usage = [item.model_dump(mode="json") for item in usage]


async def retry_usage(
    session: AsyncSession,
    job_id: uuid.UUID,
    tool: int,
    actor: str | None,
    force: bool = False,
) -> FilamentUsage:
    """Send one failed booking again (only entries never booked successfully).

    When the last attempt may have arrived, FilaMan is asked for the booking
    first; Spoolman cannot tell, so that needs `force` (may book twice).
    """
    job, usage, entry = await _pending_entry(session, job_id, tool)
    provider = await inventory.mode()
    if entry.spool_provider != provider or entry.spool_id is None:
        raise DomainError(
            status_code=409,
            detail="The spool's inventory is not the active one; dismiss the entry",
        )
    printer = await session.get(Printer, job.printer_id)
    printer_name = printer.name if printer else "unknown printer"
    try:
        sent = await book(session, provider, job, printer_name, entry, force)
    except UncertainBooking:
        raise
    except DomainError:
        _store(job, usage)
        session.add(job)
        await commit(session)
        raise
    _store(job, usage)
    session.add(job)
    how = "on retry" if actor else "by automatic retry"
    session.add(
        PrinterLogEntry(
            printer_id=job.printer_id,
            kind="spool",
            note=f"Usage of {job.filename} (T{entry.tool}) booked to "
            f"{LABELS[provider]} spool #{entry.spool_id} {how}"
            if sent
            else f"Usage of {job.filename} (T{entry.tool}) was already in "
            f"{LABELS[provider]} spool #{entry.spool_id}",
            actor=actor,
        )
    )
    await commit(session)
    return entry


async def retry_pending(session: AsyncSession) -> int:
    """Background retry of due pending bookings; returns the number booked."""
    provider = await inventory.mode()
    now = get_datetime_utc()
    jobs = (
        await session.exec(
            select(PrintJob).where(
                col(PrintJob.usage_recorded_at).is_not(None),
                col(PrintJob.finished_at) >= now - RETRY_MAX_AGE,
            )
        )
    ).all()
    due = [
        (job.id, entry.tool)
        for job in jobs
        for entry in (
            FilamentUsage.model_validate(raw) for raw in job.filament_usage or []
        )
        if _is_pending(entry)
        and entry.spool_provider == provider
        and (when := next_retry(entry, job.finished_at)) is not None
        and when <= now
    ]
    booked = 0
    for job_id, tool in due:
        try:
            await retry_usage(session, job_id, tool, None)
            booked += 1
        except DomainError:
            await session.rollback()
            await _stop_after_last(session, job_id, tool)
    return booked


async def _stop_after_last(session: AsyncSession, job_id: uuid.UUID, tool: int) -> None:
    """Log once when the last automatic attempt failed."""
    job = await session.get(PrintJob, job_id)
    if job is None:
        return
    usage = [FilamentUsage.model_validate(raw) for raw in job.filament_usage or []]
    entry = next((item for item in usage if item.tool == tool), None)
    if entry is None or entry.attempts < RETRY_MAX_ATTEMPTS or not entry.auto_retry:
        return
    entry.auto_retry = False
    _store(job, usage)
    session.add(job)
    session.add(
        PrinterLogEntry(
            printer_id=job.printer_id,
            kind="spool",
            note=f"Usage of {job.filename} (T{entry.tool}) still not booked after "
            f"{entry.attempts} attempts: retry or dismiss it under pending usage",
        )
    )
    await commit(session)


async def dismiss_usage(
    session: AsyncSession, job_id: uuid.UUID, tool: int, actor: str
) -> FilamentUsage:
    """Mark a failed booking as handled outside the app."""
    job, usage, entry = await _pending_entry(session, job_id, tool)
    entry.dismissed = True
    _store(job, usage)
    session.add(job)
    session.add(
        PrinterLogEntry(
            printer_id=job.printer_id,
            kind="spool",
            note=f"Failed usage booking of {job.filename} (T{entry.tool}) dismissed",
            actor=actor,
        )
    )
    await commit(session)
    return entry


class PendingUsageRetry:
    """Background loop of the API process retrying failed bookings."""

    def __init__(self, sessions: SessionFactory):
        self.sessions = sessions
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while True:
            await asyncio.sleep(RETRY_INTERVAL_SECONDS)
            try:
                async with self.sessions() as session:
                    await retry_pending(session)
            except Exception as exc:
                logger.warning("Pending usage retry failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task


async def pending_by_spool(
    session: AsyncSession, provider: str
) -> dict[int, list[PendingUsage]]:
    """Pending bookings of the provider's spools, by spool id."""
    result: dict[int, list[PendingUsage]] = {}
    for item in await pending_usage(session):
        if item.spool_provider == provider and item.spool_id is not None:
            result.setdefault(item.spool_id, []).append(item)
    return result


class UsageRecorder:
    """Records usage when the print tracker closes a print (API process)."""

    def __init__(self, bus: EventBus, sessions: SessionFactory):
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        for name in USAGE_EVENTS:
            self.scope.subscribe(name, self.receive)

    async def receive(
        self, _event: str, data: EventData, _caller: str | None = None
    ) -> None:
        if not isinstance(data, domain_events.PrintEvent):
            return
        try:
            async with self.sessions() as session:
                await record_usage(session, data.job_id)
        except Exception as exc:
            logger.warning("Filament usage recording failed (%s)", type(exc).__name__)

    def close(self) -> None:
        self.scope.close()

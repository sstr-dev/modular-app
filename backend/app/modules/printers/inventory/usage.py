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
"""

import logging
import uuid
from collections.abc import Callable
from pathlib import PurePosixPath

from pydantic import BaseModel
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus, EventScope
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers import costs, energy, inventory
from app.modules.printers.inventory import stock
from app.modules.printers.inventory.base import LABELS
from app.modules.printers.models import Printer, PrinterLogEntry, PrintFile, PrintJob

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


def _positive(value) -> float | None:
    return float(value) if isinstance(value, int | float) and value > 0 else None


def planned_tools(source: PrintFile | dict | None) -> list[dict]:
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
    from app.modules.printers.profiles import profile_for_filament

    for entry in usage:
        if (
            entry.profile_id is not None
            or not provider
            or entry.spool_provider != provider
            or entry.spool_id is None
        ):
            continue
        try:
            spool = await inventory.PROVIDERS[provider].get_spool(entry.spool_id)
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

    Failed bookings keep their error on the entry and in the printer log; they
    are not retried automatically to rule out double booking.
    """
    job = await session.get(PrintJob, job_id)
    if job is None or job.usage_recorded_at is not None or job.finished_at is None:
        return None
    printer = await session.get(Printer, job.printer_id)
    if printer is None:
        return None
    usage = plan_usage(job, printer, await find_file(session, job.filename))
    provider = await inventory.active()
    await _link_profiles(session, provider, usage)
    for entry in usage:
        if not provider or entry.spool_provider != provider or entry.spool_id is None:
            continue
        try:
            await inventory.PROVIDERS[provider].use(
                entry.spool_id,
                entry.used_mm,
                entry.used_g,
                f"{job.filename} (T{entry.tool}) on {printer.name}",
            )
            entry.reported = True
        except DomainError as exc:
            entry.error = exc.detail
            session.add(
                PrinterLogEntry(
                    printer_id=printer.id,
                    kind="spool",
                    note=f"Usage of {job.filename} (T{entry.tool}) not booked to "
                    f"{LABELS[provider]} spool #{entry.spool_id}: {exc.detail}",
                )
            )
            continue
        try:
            spool = await inventory.PROVIDERS[provider].get_spool(entry.spool_id)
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


class UsageRecorder:
    """Records usage when the print tracker closes a print (API process)."""

    def __init__(self, bus: EventBus, sessions: Callable[[], AsyncSession]):
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        for name in USAGE_EVENTS:
            self.scope.subscribe(name, self.receive)

    async def receive(self, _event: str, data, _caller=None) -> None:
        try:
            async with self.sessions() as session:
                await record_usage(session, data.job_id)
        except Exception as exc:
            logger.warning("Filament usage recording failed (%s)", type(exc).__name__)

    def close(self) -> None:
        self.scope.close()

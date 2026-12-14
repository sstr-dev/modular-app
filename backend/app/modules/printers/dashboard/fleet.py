"""Fleet summary: live state counts, attention list and recorded print statistics."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlmodel import col, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.maintenance.service import due_printers
from app.modules.printers.dashboard.overview import PrinterOverview, overview
from app.modules.printers.models import Printer, PrintJob
from app.modules.production.models import Dispatch
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/printer-dashboard",
    tags=["printers"],
    dependencies=[Depends(require_permission("printers:read"))],
)

# Upper bound for one summary; larger fleets should filter by group.
MAX_PRINTERS = 1000
ATTENTION_STATES = {"error", "paused"}


class FleetPrinter(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: str
    name: str
    group: str | None
    state: str
    connection: str
    is_held: bool
    filename: str | None = None
    progress: float | None = None
    remaining_seconds: float | None = None
    reason: str | None = None


class FleetStats(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    success_rate: float | None = None
    print_hours: float = 0
    filament_m: float = 0
    utilization: float | None = None


class FleetSummary(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    active: int
    decommissioned: int
    held: int
    states: dict[str, int]
    live_available: bool
    finishing_soon: list[FleetPrinter]
    attention: list[FleetPrinter]
    period_hours: int
    stats: FleetStats


def remaining(view: PrinterOverview) -> float | None:
    if (
        view.state != "printing"
        or view.estimated_duration is None
        or view.print_duration is None
    ):
        return None
    return max(0.0, view.estimated_duration - view.print_duration)


def as_fleet(view: PrinterOverview, reason: str | None = None) -> FleetPrinter:
    return FleetPrinter(
        id=str(view.id),
        name=view.name,
        group=view.group,
        state=view.state,
        connection=view.connection,
        is_held=view.is_held,
        filename=view.filename,
        progress=view.progress,
        remaining_seconds=remaining(view),
        reason=reason,
    )


def live_state(view: PrinterOverview) -> str:
    """Bucket a printer for counting; stale/offline readings are not trusted."""
    if view.connection in {"offline", "unknown"}:
        return "offline"
    if view.state in {"standby", "idle", "complete", "completed", "cancelled"}:
        return "idle"
    return view.state if view.state in {"printing", "paused", "error"} else "unknown"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def print_stats(
    session: AsyncSession,
    since: datetime,
    now: datetime,
    group: str | None,
    active_printers: int,
) -> FleetStats:
    query = (
        select(PrintJob)
        .join(Printer, col(Printer.id) == col(PrintJob.printer_id))
        .where(
            or_(
                col(PrintJob.finished_at).is_(None),
                col(PrintJob.finished_at) >= since,
            ),
            col(PrintJob.started_at) <= now,
        )
    )
    if group is not None:
        query = query.where(Printer.group == group)
    stats = FleetStats()
    busy_seconds = 0.0
    for job in (await session.exec(query)).all():
        end = _aware(job.finished_at) if job.finished_at else now
        overlap = (min(end, now) - max(_aware(job.started_at), since)).total_seconds()
        busy_seconds += max(0.0, overlap)
        if job.finished_at is None or _aware(job.finished_at) < since:
            continue
        if job.state == "completed":
            stats.completed += 1
        elif job.state in {"failed", "interrupted"}:
            stats.failed += 1
        elif job.state == "cancelled":
            stats.cancelled += 1
        stats.print_hours += (job.print_duration or 0) / 3600
        stats.filament_m += (job.filament_used_mm or 0) / 1000
    finished = stats.completed + stats.failed
    stats.success_rate = stats.completed / finished if finished else None
    capacity = active_printers * (now - since).total_seconds()
    stats.utilization = min(1.0, busy_seconds / capacity) if capacity else None
    stats.print_hours = round(stats.print_hours, 2)
    stats.filament_m = round(stats.filament_m, 2)
    return stats


@router.get("/summary", response_model=FleetSummary)
async def fleet_summary(
    session: SessionDep,
    group: Annotated[str | None, Query(max_length=128)] = None,
    period_hours: Annotated[int, Query(ge=1, le=24 * 31)] = 24,
    soon_limit: Annotated[int, Query(ge=1, le=50)] = 8,
) -> FleetSummary:
    """Counts and lists for a wall display; utilization uses recorded prints."""
    board = await overview(session, 0, MAX_PRINTERS, group, None, False)
    decommissioned_query = select(func.count()).where(Printer.is_active == False)  # noqa: E712
    if group is not None:
        decommissioned_query = decommissioned_query.where(Printer.group == group)
    decommissioned = (await session.exec(decommissioned_query)).one()
    states = dict.fromkeys(
        ("printing", "paused", "idle", "error", "offline", "unknown"), 0
    )
    confirming = set(
        (
            await session.exec(
                select(Dispatch.printer_id).where(
                    Dispatch.status == "awaiting_confirmation"
                )
            )
        ).all()
    )
    maintenance = await due_printers(session)
    attention = []
    for view in board.data:
        bucket = live_state(view)
        states[bucket] += 1
        if view.id in confirming:
            attention.append(as_fleet(view, "confirm"))
        elif bucket in ATTENTION_STATES:
            attention.append(as_fleet(view, bucket))
        elif view.is_held:
            attention.append(as_fleet(view, "held"))
        elif bucket == "offline" and board.live_available:
            attention.append(as_fleet(view, "offline"))
        elif view.id in maintenance:
            attention.append(as_fleet(view, "maintenance"))
    order = {
        "error": 0,
        "confirm": 1,
        "paused": 2,
        "held": 3,
        "offline": 4,
        "maintenance": 5,
    }
    attention.sort(key=lambda item: (order.get(item.reason or "", 9), item.name))
    soon = sorted(
        (as_fleet(view) for view in board.data if remaining(view) is not None),
        key=lambda item: item.remaining_seconds or 0,
    )[:soon_limit]
    now = get_datetime_utc().astimezone(UTC)
    return FleetSummary(
        active=len(board.data),
        decommissioned=decommissioned,
        held=sum(1 for view in board.data if view.is_held),
        states=states,
        live_available=board.live_available,
        finishing_soon=soon,
        attention=attention,
        period_hours=period_hours,
        stats=await print_stats(
            session,
            now - timedelta(hours=period_hours),
            now,
            group,
            len(board.data),
        ),
    )


class FleetMonth(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    month: str  # YYYY-MM in the app's default timezone
    prints: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0
    success_rate: float | None = None
    print_hours: float = 0
    filament_m: float = 0
    material_g: float = 0
    energy_kwh: float = 0
    cost: float = 0
    currency: str | None = None


def _months(now: datetime, count: int) -> list[str]:
    year, month = now.year, now.month
    result = []
    for _ in range(count):
        result.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return result[::-1]


async def monthly_history(
    session: AsyncSession, months: int, group: str | None
) -> list[FleetMonth]:
    """Finished prints per calendar month (oldest first), including empty months."""
    from zoneinfo import ZoneInfo

    from app.modules.app_settings.service import read_settings

    zone = ZoneInfo((await read_settings(session)).default_timezone)
    now = get_datetime_utc().astimezone(zone)
    keys = _months(now, months)
    first_year, first_month = (int(part) for part in keys[0].split("-"))
    since = datetime(first_year, first_month, 1, tzinfo=zone)
    query = (
        select(PrintJob)
        .join(Printer, col(Printer.id) == col(PrintJob.printer_id))
        .where(
            col(PrintJob.finished_at).is_not(None),
            col(PrintJob.finished_at) >= since.astimezone(UTC),
        )
    )
    if group is not None:
        query = query.where(Printer.group == group)
    buckets = {key: FleetMonth(month=key) for key in keys}
    for job in (await session.exec(query)).all():
        finished = _aware(job.finished_at).astimezone(zone)  # type: ignore[arg-type]
        bucket = buckets.get(f"{finished.year:04d}-{finished.month:02d}")
        if bucket is None:
            continue
        bucket.prints += 1
        if job.state == "completed":
            bucket.completed += 1
        elif job.state in {"failed", "interrupted"}:
            bucket.failed += 1
        elif job.state == "cancelled":
            bucket.cancelled += 1
        bucket.print_hours += (job.print_duration or 0) / 3600
        bucket.filament_m += (job.filament_used_mm or 0) / 1000
        cost = job.cost or {}
        if isinstance(cost.get("total"), int | float):
            bucket.cost += cost["total"]
            bucket.material_g += cost.get("material_g") or 0
            bucket.energy_kwh += cost.get("energy_kwh") or 0
            bucket.currency = bucket.currency or cost.get("currency")
    for bucket in buckets.values():
        closed = bucket.completed + bucket.failed
        bucket.success_rate = bucket.completed / closed if closed else None
        for name in ("print_hours", "filament_m", "material_g", "energy_kwh", "cost"):
            setattr(bucket, name, round(getattr(bucket, name), 2))
    return list(buckets.values())


@router.get("/history", response_model=list[FleetMonth])
async def fleet_history(
    session: SessionDep,
    group: Annotated[str | None, Query(max_length=128)] = None,
    months: Annotated[int, Query(ge=1, le=36)] = 12,
) -> list[FleetMonth]:
    """Recorded prints per month for long-term trends (finished prints only)."""
    return await monthly_history(session, months, group)


class EnergyPrinter(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: str
    name: str
    prints: int = 0
    energy_kwh: float = 0
    measured_kwh: float = 0
    estimated_kwh: float = 0
    energy_cost: float = 0


class EnergyMonth(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    month: str  # YYYY-MM in the app's default timezone
    # kWh per printer id; printers without energy in that month are omitted.
    printers: dict[str, float]


class EnergyHistory(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    months: list[EnergyMonth]
    # Sorted by energy, highest first.
    printers: list[EnergyPrinter]
    total_kwh: float = 0
    energy_cost: float = 0
    currency: str | None = None
    # Finished prints without a cost snapshot or measured energy.
    without_energy: int = 0


def job_energy(job: PrintJob) -> tuple[float, str, float] | None:
    """kWh, source and energy cost of a finished print, if known."""
    cost = job.cost or {}
    kwh = cost.get("energy_kwh")
    if isinstance(kwh, int | float):
        return (
            float(kwh),
            cost.get("energy_source") or "estimated",
            float(cost.get("energy") or 0),
        )
    if job.energy_kwh is not None:
        return job.energy_kwh, "measured", 0.0
    return None


async def energy_history(
    session: AsyncSession, months: int, group: str | None
) -> EnergyHistory:
    """Energy of finished prints per printer and calendar month (oldest first)."""
    from zoneinfo import ZoneInfo

    from app.modules.app_settings.service import read_settings

    zone = ZoneInfo((await read_settings(session)).default_timezone)
    now = get_datetime_utc().astimezone(zone)
    keys = _months(now, months)
    first_year, first_month = (int(part) for part in keys[0].split("-"))
    since = datetime(first_year, first_month, 1, tzinfo=zone)
    query = (
        select(PrintJob, Printer)
        .join(Printer, col(Printer.id) == col(PrintJob.printer_id))
        .where(
            col(PrintJob.finished_at).is_not(None),
            col(PrintJob.finished_at) >= since.astimezone(UTC),
        )
    )
    if group is not None:
        query = query.where(Printer.group == group)
    buckets: dict[str, dict[str, float]] = {key: {} for key in keys}
    printers: dict[str, EnergyPrinter] = {}
    result = EnergyHistory(months=[], printers=[])
    for job, printer in (await session.exec(query)).all():
        finished = _aware(job.finished_at).astimezone(zone)  # type: ignore[arg-type]
        bucket = buckets.get(f"{finished.year:04d}-{finished.month:02d}")
        if bucket is None:
            continue
        energy = job_energy(job)
        if energy is None:
            result.without_energy += 1
            continue
        kwh, source, cost = energy
        key = str(printer.id)
        entry = printers.setdefault(key, EnergyPrinter(id=key, name=printer.name))
        entry.prints += 1
        entry.energy_kwh += kwh
        if source == "measured":
            entry.measured_kwh += kwh
        else:
            entry.estimated_kwh += kwh
        entry.energy_cost += cost
        bucket[key] = bucket.get(key, 0.0) + kwh
        result.currency = result.currency or (job.cost or {}).get("currency")
    for entry in printers.values():
        for name in ("energy_kwh", "measured_kwh", "estimated_kwh", "energy_cost"):
            setattr(entry, name, round(getattr(entry, name), 3))
    result.printers = sorted(
        printers.values(), key=lambda item: (-item.energy_kwh, item.name)
    )
    result.months = [
        EnergyMonth(
            month=key,
            printers={pid: round(kwh, 3) for pid, kwh in values.items()},
        )
        for key, values in buckets.items()
    ]
    result.total_kwh = round(sum(item.energy_kwh for item in result.printers), 3)
    result.energy_cost = round(sum(item.energy_cost for item in result.printers), 2)
    return result


@router.get("/energy-history", response_model=EnergyHistory)
async def fleet_energy(
    session: SessionDep,
    group: Annotated[str | None, Query(max_length=128)] = None,
    months: Annotated[int, Query(ge=1, le=36)] = 6,
) -> EnergyHistory:
    """Energy per printer and month from finished prints (measured or estimated)."""
    return await energy_history(session, months, group)

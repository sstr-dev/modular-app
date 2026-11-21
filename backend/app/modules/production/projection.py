"""Forward projection of automatic dispatch: what each printer prints next.

A prediction, not a queue: nothing is reserved or dispatched. It replays the
dispatcher's selection rules (production.service.plan) against a simulated clock,
with an operator step (changeover) between plates that waits for staffed hours.
Material changes and failed prints are not predicted.
"""

import heapq
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers.models import Printer, PrintFile
from app.modules.production import service
from app.modules.production.config import get_settings
from app.modules.production.models import Dispatch, Part, Project
from app.modules.production.schemas import ACTIVE_DISPATCH

if TYPE_CHECKING:
    from app.modules.printers.dashboard.overview import PrinterOverview

IDLE = {"idle", "standby", "completed", "complete", "cancelled"}


class ScheduleBlock(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    # current: printing now; operator: waiting for a person; projected: predicted
    kind: str
    start: datetime
    end: datetime
    project_id: uuid.UUID | None = None
    project_name: str | None = None
    part_name: str | None = None
    filename: str | None = None


class ScheduleLane(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: uuid.UUID
    name: str
    model: str | None
    group: str | None
    # free | busy | blocked | unavailable
    status: str
    reason: str | None = None
    blocks: list[ScheduleBlock]


class ProjectFinish(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: uuid.UUID
    name: str
    finish_at: datetime | None
    remaining_qty: int


class Assumptions(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    changeover_minutes: int
    staffed_hours: str | None
    default_print_minutes: int
    timezone: str


class Schedule(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    generated_at: datetime
    horizon_end: datetime
    assumptions: Assumptions
    printers: list[ScheduleLane]
    projects: list[ProjectFinish]


def next_staffed(moment: datetime, staffed: tuple[int, int] | None) -> datetime:
    """The moment itself if staffed, else the start of the next staffed window."""
    if staffed is None:
        return moment
    local = moment.astimezone()
    minute = local.hour * 60 + local.minute
    start, end = staffed
    inside = start <= minute < end if start < end else minute >= start or minute < end
    if inside:
        return moment
    opening = local.replace(
        hour=start // 60, minute=start % 60, second=0, microsecond=0
    )
    if opening <= local:
        opening += timedelta(days=1)
    return opening.astimezone(UTC)


async def project_schedule(
    session: AsyncSession,
    live: dict[uuid.UUID, PrinterOverview],
    now: datetime,
    hours: int,
) -> Schedule:
    settings = get_settings()
    staffed = settings.staffed
    changeover = timedelta(minutes=settings.PRODUCTION_CHANGEOVER_MINUTES)
    default_duration = timedelta(minutes=settings.PRODUCTION_DEFAULT_PRINT_MINUTES)
    horizon = now + timedelta(hours=hours)

    def operator_step(moment: datetime) -> datetime:
        return next_staffed(moment, staffed) + changeover

    projects = (
        await session.exec(
            select(Project)
            .where(Project.status == "active", Project.auto_dispatch == True)  # noqa: E712
            .order_by(col(Project.priority), col(Project.created_at))
        )
    ).all()
    parts = await service._parts(session, [project.id for project in projects])
    remaining = {
        part["id"]: part["remaining_qty"] for rows in parts.values() for part in rows
    }
    last_end: dict[uuid.UUID, datetime] = {}

    active = {
        dispatch.printer_id: (dispatch, part_name, project)
        for dispatch, part_name, project in (
            await session.exec(
                select(Dispatch, Part.name, Project)
                .join(Part, col(Part.id) == col(Dispatch.part_id))
                .join(Project, col(Project.id) == col(Part.project_id))
                .where(col(Dispatch.status).in_(ACTIVE_DISPATCH))
            )
        ).all()
    }
    printers = (
        await session.exec(
            select(Printer)
            .where(Printer.is_active == True)  # noqa: E712
            .order_by(col(Printer.name))
        )
    ).all()

    lanes: dict[uuid.UUID, ScheduleLane] = {}
    queue: list[tuple[datetime, str, uuid.UUID]] = []
    for printer in printers:
        view = live.get(printer.id)
        lane = ScheduleLane(
            id=printer.id,
            name=printer.name,
            model=printer.model or printer.detected_model,
            group=printer.group,
            status="free",
            blocks=[],
        )
        lanes[printer.id] = lane
        dispatch, part_name, project = active.get(printer.id, (None, None, None))
        labels: dict[str, Any] = {
            "project_id": project.id if project else None,
            "project_name": project.name if project else None,
            "part_name": part_name,
        }
        if view is None or view.connection != "online":
            lane.status, lane.reason = "unavailable", "No live data"
            continue
        if view.state in {"printing", "paused"}:
            left = (
                timedelta(
                    seconds=max(0.0, view.estimated_duration - view.print_duration)
                )
                if view.estimated_duration is not None
                and view.print_duration is not None
                else default_duration
            )
            end = now + left
            lane.status = "busy"
            lane.reason = "Paused" if view.state == "paused" else None
            lane.blocks.append(
                ScheduleBlock(
                    kind="current", start=now, end=end, filename=view.filename, **labels
                )
            )
            if dispatch is not None:
                last_end[dispatch.part_id] = max(
                    end, last_end.get(dispatch.part_id, end)
                )
            free = operator_step(end)
        elif (
            dispatch and dispatch.status == "awaiting_confirmation"
        ) or printer.is_held:
            lane.status = "blocked"
            lane.reason = (
                "Waiting for confirmation"
                if dispatch and dispatch.status == "awaiting_confirmation"
                else "Held"
            )
            free = operator_step(now)
            lane.blocks.append(
                ScheduleBlock(kind="operator", start=now, end=free, **labels)
            )
        elif view.state in IDLE and dispatch is None:
            free = now
        elif dispatch is not None:
            # Sent but not reported printing yet: assume it starts now.
            lane.status = "busy"
            free = now
        else:
            lane.status, lane.reason = "unavailable", f"State: {view.state}"
            continue
        heapq.heappush(queue, (free, printer.name, printer.id))

    by_id = {printer.id: printer for printer in printers}
    while queue:
        free, _, printer_id = heapq.heappop(queue)
        if free >= horizon:
            continue
        printer = by_id[printer_id]
        choice = None
        for project in projects:
            if project.printer_group and project.printer_group != printer.group:
                continue
            if not service.filament_matches(project, printer):
                continue
            for part in parts.get(project.id, []):
                if remaining[part["id"]] <= 0:
                    continue
                file = service.choose_file(
                    [PrintFile.model_validate(item) for item in part["files"]], printer
                )
                if file is not None:
                    choice = (project, part, file)
                    break
            if choice:
                break
        if choice is None:
            continue
        project, part, file = choice
        duration = (
            timedelta(seconds=file.estimated_seconds)
            if file.estimated_seconds
            else default_duration
        )
        end = free + duration
        lanes[printer_id].blocks.append(
            ScheduleBlock(
                kind="projected",
                start=free,
                end=end,
                project_id=project.id,
                project_name=project.name,
                part_name=part["name"],
                filename=file.filename,
            )
        )
        remaining[part["id"]] -= file.parts_per_plate
        last_end[part["id"]] = max(end, last_end.get(part["id"], end))
        heapq.heappush(queue, (operator_step(end), printer.name, printer_id))

    finishes = []
    for project in projects:
        rows = parts.get(project.id, [])
        left = sum(max(0, remaining[part["id"]]) for part in rows)
        ends = [last_end[part["id"]] for part in rows if part["id"] in last_end]
        finish = None
        if rows and left == 0:
            finish = max(ends) if ends else now
        finishes.append(
            ProjectFinish(
                id=project.id, name=project.name, finish_at=finish, remaining_qty=left
            )
        )
    return Schedule(
        generated_at=now,
        horizon_end=horizon,
        assumptions=Assumptions(
            changeover_minutes=settings.PRODUCTION_CHANGEOVER_MINUTES,
            staffed_hours=settings.PRODUCTION_STAFFED_HOURS or None,
            default_print_minutes=settings.PRODUCTION_DEFAULT_PRINT_MINUTES,
            timezone=str(datetime.now().astimezone().tzinfo),
        ),
        printers=list(lanes.values()),
        projects=finishes,
    )

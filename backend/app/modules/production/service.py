"""Projects, parts and dispatching plates to printers with operator sign-off."""

import logging
import re
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from sqlalchemy import update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from app.core import domain_events
from app.core.database import SessionFactory, commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.maintenance.service import due_printers
from app.modules.printers import printer_log
from app.modules.printers import service as printers
from app.modules.printers.config import get_settings as printer_settings
from app.modules.printers.files import service as print_files
from app.modules.printers.models import (
    Printer,
    PrinterLogEntry,
    PrintFile,
    PrintJob,
)
from app.modules.printers.power import costs
from app.modules.production.models import Dispatch, Part, PartFile, Project

if TYPE_CHECKING:
    from app.modules.printers.dashboard.overview import PrinterOverview
from app.modules.production.schemas import (
    ACTIVE_DISPATCH,
    PartCreate,
    PartUpdate,
    ProjectCreate,
    ProjectUpdate,
)

logger = logging.getLogger(__name__)

# Base URL of the latest operator request; used for automatic dispatch when
# PRINT_FILES_PUBLIC_URL is not configured.
last_base_url: str | None = None


def normalized(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def model_matches(file_model: str | None, printer: Printer) -> bool:
    """Files without a printer model fit every printer."""
    if not file_model:
        return True
    printer_model = normalized(printer.model or printer.detected_model)
    wanted = normalized(file_model)
    return bool(printer_model) and (wanted in printer_model or printer_model in wanted)


# Read models ---------------------------------------------------------------


async def _in_progress(
    session: AsyncSession, part_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not part_ids:
        return {}
    rows = (
        await session.exec(
            select(Dispatch.part_id, func.sum(Dispatch.parts_per_plate))
            .where(
                col(Dispatch.part_id).in_(part_ids),
                col(Dispatch.status).in_(ACTIVE_DISPATCH),
            )
            .group_by(col(Dispatch.part_id))
        )
    ).all()
    return {part_id: int(total or 0) for part_id, total in rows}


async def _files(
    session: AsyncSession, part_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[PrintFile]]:
    result: dict[uuid.UUID, list[PrintFile]] = defaultdict(list)
    if not part_ids:
        return result
    rows = (
        await session.exec(
            select(PartFile.part_id, PrintFile)
            .join(PrintFile, col(PrintFile.id) == col(PartFile.file_id))
            .where(col(PartFile.part_id).in_(part_ids))
            .order_by(col(PrintFile.filename))
        )
    ).all()
    for part_id, item in rows:
        result[part_id].append(item)
    return result


def part_view(
    part: Part,
    in_progress: int,
    files: list[PrintFile],
    cost: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        **part.model_dump(),
        "in_progress_qty": in_progress,
        "remaining_qty": max(0, part.target_qty - part.completed_qty - in_progress),
        "files": [item.model_dump() for item in files],
        **(cost or {}),
    }


# Dispatches whose good quantity is final; their cost counts toward unit cost.
SETTLED_DISPATCH = ("completed", "failed", "cancelled")


async def _part_costs(
    session: AsyncSession, parts: list[Part], files: dict[uuid.UUID, list[PrintFile]]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Estimated and actual cost per part.

    Estimate: cheapest part file per piece (one plate / parts per plate) with
    default power and hourly rate. Actual: cost snapshots of the dispatched
    prints, failed ones included; unit cost divides the settled prints' cost by
    their good pieces.
    """
    ctx = await costs.load_context(session)
    spent: dict[uuid.UUID, float] = defaultdict(float)
    settled: dict[uuid.UUID, float] = defaultdict(float)
    good: dict[uuid.UUID, int] = defaultdict(int)
    if parts:
        rows = (
            await session.exec(
                select(Dispatch.part_id, Dispatch.status, Dispatch.good_qty, PrintJob)
                .join(PrintJob, col(PrintJob.id) == col(Dispatch.print_job_id))
                .where(col(Dispatch.part_id).in_([part.id for part in parts]))
            )
        ).all()
        for part_id, status, good_qty, job in rows:
            total = (job.cost or {}).get("total")
            if not isinstance(total, int | float):
                continue
            spent[part_id] += total
            if status in SETTLED_DISPATCH:
                settled[part_id] += total
                good[part_id] += good_qty or 0
    result: dict[uuid.UUID, dict[str, Any]] = {}
    for part in parts:
        estimates = [
            cost.total / max(1, item.parts_per_plate)
            for item in files.get(part.id, [])
            if (cost := costs.file_estimate(ctx, item)) is not None
        ]
        result[part.id] = {
            "currency": ctx.settings.currency,
            "estimated_unit_cost": round(min(estimates), 4) if estimates else None,
            "actual_cost": round(spent[part.id], 4) if part.id in spent else None,
            "unit_cost": round(settled[part.id] / good[part.id], 4)
            if good[part.id]
            else None,
            "good_qty": good[part.id],
            "settled_cost": settled[part.id],
        }
    return result


async def _parts(
    session: AsyncSession, project_ids: list[uuid.UUID], with_costs: bool = False
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    parts = (
        await session.exec(
            select(Part)
            .where(col(Part.project_id).in_(project_ids))
            .order_by(col(Part.position), col(Part.created_at))
        )
    ).all()
    ids = [part.id for part in parts]
    progress, files = await _in_progress(session, ids), await _files(session, ids)
    part_costs = await _part_costs(session, list(parts), files) if with_costs else {}
    result: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for part in parts:
        result[part.project_id].append(
            part_view(
                part,
                progress.get(part.id, 0),
                files.get(part.id, []),
                part_costs.get(part.id),
            )
        )
    return result


async def parts_with_costs(
    session: AsyncSession, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Part views per project including costs, e.g. for exports."""
    return await _parts(session, project_ids, with_costs=True)


def project_costs(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Project totals from part costs (parts listed with costs)."""
    if not parts or "estimated_unit_cost" not in parts[0]:
        return {}
    estimates = [part["estimated_unit_cost"] for part in parts]
    actual = [part["actual_cost"] for part in parts if part["actual_cost"] is not None]
    good = sum(part["good_qty"] for part in parts)
    settled = sum(part["settled_cost"] for part in parts)
    return {
        "currency": parts[0]["currency"],
        # Whole target quantity; None unless every part has an estimate.
        "estimated_cost": round(
            sum(
                estimate * part["target_qty"]
                for estimate, part in zip(estimates, parts, strict=True)
            ),
            2,
        )
        if all(estimate is not None for estimate in estimates)
        else None,
        "actual_cost": round(sum(actual), 4) if actual else None,
        "unit_cost": round(settled / good, 4) if good else None,
    }


def project_view(project: Project, parts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        **project.model_dump(),
        **project_costs(parts),
        "target_qty": sum(part["target_qty"] for part in parts),
        "completed_qty": sum(
            min(part["completed_qty"], part["target_qty"]) for part in parts
        ),
        "part_count": len(parts),
        "open_parts": sum(
            1 for part in parts if part["completed_qty"] < part["target_qty"]
        ),
    }


async def list_projects(
    session: AsyncSession, status: str | None, skip: int, limit: int
) -> dict[str, Any]:
    query = select(Project)
    if status:
        query = query.where(Project.status == status)
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    projects = (
        await session.exec(
            query.order_by(col(Project.priority), col(Project.created_at))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    parts = await _parts(session, [project.id for project in projects], with_costs=True)
    return {
        "data": [project_view(item, parts.get(item.id, [])) for item in projects],
        "count": count,
    }


async def get_project(session: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise DomainError(status_code=404, detail="Project not found")
    return project


async def project_detail(
    session: AsyncSession, project_id: uuid.UUID
) -> dict[str, Any]:
    project = await get_project(session, project_id)
    parts = (await _parts(session, [project.id], with_costs=True)).get(project.id, [])
    return {**project_view(project, parts), "parts": parts}


async def get_part(session: AsyncSession, part_id: uuid.UUID) -> Part:
    part = await session.get(Part, part_id)
    if part is None:
        raise DomainError(status_code=404, detail="Part not found")
    return part


# Writes --------------------------------------------------------------------


async def create_project(session: AsyncSession, body: ProjectCreate) -> dict[str, Any]:
    project = Project.model_validate(body)
    session.add(project)
    await commit(session)
    return await project_detail(session, project.id)


async def update_project(
    session: AsyncSession, project_id: uuid.UUID, body: ProjectUpdate
) -> dict[str, Any]:
    project = await get_project(session, project_id)
    for name, value in body.model_dump().items():
        setattr(project, name, value)
    project.updated_at = get_datetime_utc()
    session.add(project)
    await commit(session)
    return await project_detail(session, project_id)


async def delete_project(session: AsyncSession, project_id: uuid.UUID) -> None:
    project = await get_project(session, project_id)
    if await _active_dispatches(session, project_id=project_id):
        raise DomainError(
            status_code=409, detail="Project has prints in progress; cancel them first"
        )
    await session.delete(project)
    await commit(session)


async def _set_files(
    session: AsyncSession, part: Part, file_ids: list[uuid.UUID]
) -> None:
    for file_id in set(file_ids):
        if await session.get(PrintFile, file_id) is None:
            raise DomainError(status_code=422, detail="Unknown print file")
    for link in (
        await session.exec(select(PartFile).where(PartFile.part_id == part.id))
    ).all():
        await session.delete(link)
    await session.flush()
    for file_id in set(file_ids):
        session.add(PartFile(part_id=part.id, file_id=file_id))


async def create_part(
    session: AsyncSession, project_id: uuid.UUID, body: PartCreate
) -> dict[str, Any]:
    await get_project(session, project_id)
    position = (
        await session.exec(
            select(func.coalesce(func.max(Part.position), -1)).where(
                Part.project_id == project_id
            )
        )
    ).one()
    part = Part(
        project_id=project_id,
        name=body.name,
        target_qty=body.target_qty,
        position=position + 1,
    )
    session.add(part)
    await session.flush()
    await _set_files(session, part, body.file_ids)
    await commit(session)
    return await project_detail(session, project_id)


async def update_part(
    session: AsyncSession, part_id: uuid.UUID, body: PartUpdate
) -> dict[str, Any]:
    part = await get_part(session, part_id)
    part.name, part.target_qty = body.name, body.target_qty
    if body.completed_qty is not None:
        part.completed_qty = body.completed_qty
    session.add(part)
    if body.file_ids is not None:
        await _set_files(session, part, body.file_ids)
    await _refresh_project_status(session, part.project_id)
    await commit(session)
    return await project_detail(session, part.project_id)


async def delete_part(session: AsyncSession, part_id: uuid.UUID) -> dict[str, Any]:
    part = await get_part(session, part_id)
    if await _active_dispatches(session, part_id=part_id):
        raise DomainError(
            status_code=409, detail="Part has prints in progress; cancel them first"
        )
    project_id = part.project_id
    await session.delete(part)
    await commit(session)
    return await project_detail(session, project_id)


async def _active_dispatches(
    session: AsyncSession,
    *,
    project_id: uuid.UUID | None = None,
    part_id: uuid.UUID | None = None,
    printer_id: uuid.UUID | None = None,
) -> list[Dispatch]:
    query = select(Dispatch).where(col(Dispatch.status).in_(ACTIVE_DISPATCH))
    if part_id:
        query = query.where(Dispatch.part_id == part_id)
    if printer_id:
        query = query.where(Dispatch.printer_id == printer_id)
    if project_id:
        query = query.join(Part, col(Part.id) == col(Dispatch.part_id)).where(
            Part.project_id == project_id
        )
    return list((await session.exec(query)).all())


async def _refresh_project_status(session: AsyncSession, project_id: uuid.UUID) -> bool:
    """Complete an active project once every part reached its target."""
    project = await get_project(session, project_id)
    parts = (
        await session.exec(select(Part).where(Part.project_id == project_id))
    ).all()
    done = bool(parts) and all(part.completed_qty >= part.target_qty for part in parts)
    if done and project.status == "active":
        project.status = "completed"
        project.updated_at = get_datetime_utc()
        session.add(project)
        return True
    if not done and project.status == "completed":
        project.status = "active"
        project.updated_at = get_datetime_utc()
        session.add(project)
    return False


# Dispatch views ------------------------------------------------------------


async def dispatch_rows(
    session: AsyncSession, query: SelectOfScalar[Dispatch], skip: int, limit: int
) -> dict[str, Any]:
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (
        await session.exec(
            select(Dispatch, col(Part.name), Project, col(Printer.name))
            .join(Part, col(Part.id) == col(Dispatch.part_id))
            .join(Project, col(Project.id) == col(Part.project_id))
            .join(Printer, col(Printer.id) == col(Dispatch.printer_id))
            .where(col(Dispatch.id).in_(select(query.subquery().c.id)))
            .order_by(col(Dispatch.created_at).desc())
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {
        "data": [
            {
                **dispatch.model_dump(),
                "part_name": part_name,
                "project_id": project.id,
                "project_name": project.name,
                "printer_name": printer_name,
            }
            for dispatch, part_name, project, printer_name in rows
        ],
        "count": count,
    }


async def list_dispatches(
    session: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    printer_id: uuid.UUID | None,
    active: bool,
    skip: int,
    limit: int,
) -> dict[str, Any]:
    query = select(Dispatch)
    if active:
        query = query.where(col(Dispatch.status).in_(ACTIVE_DISPATCH))
    if printer_id:
        query = query.where(Dispatch.printer_id == printer_id)
    if project_id:
        query = query.join(Part, col(Part.id) == col(Dispatch.part_id)).where(
            Part.project_id == project_id
        )
    return await dispatch_rows(session, query, skip, limit)


async def get_dispatch_view(
    session: AsyncSession, dispatch_id: uuid.UUID
) -> dict[str, Any]:
    result = await dispatch_rows(
        session, select(Dispatch).where(Dispatch.id == dispatch_id), 0, 1
    )
    if not result["data"]:
        raise DomainError(status_code=404, detail="Dispatch not found")
    view: dict[str, Any] = result["data"][0]
    return view


# Events and log ------------------------------------------------------------


async def _event(
    session: AsyncSession,
    name: str,
    project: Project,
    part: Part | None = None,
    printer: Printer | None = None,
    dispatch: Dispatch | None = None,
    **values: Any,
) -> None:
    await domain_events.publish(
        session,
        name,
        domain_events.ProductionEvent(
            project_id=project.id,
            project_name=project.name,
            part_id=part.id if part else None,
            part_name=part.name if part else None,
            printer_id=printer.id if printer else None,
            printer_name=printer.name if printer else None,
            dispatch_id=dispatch.id if dispatch else None,
            filename=dispatch.filename if dispatch else None,
            completed_qty=part.completed_qty if part else None,
            target_qty=part.target_qty if part else None,
            **values,
        ),
        caller="production",
    )


def _log(printer_id: uuid.UUID, note: str, actor: str | None) -> PrinterLogEntry:
    return PrinterLogEntry(
        printer_id=printer_id, kind="production", note=note, actor=actor
    )


# Dispatching ---------------------------------------------------------------


def choose_file(files: list[PrintFile], printer: Printer) -> PrintFile | None:
    """Prefer a file sliced for the printer's model over generic files."""
    specific = [
        item
        for item in files
        if item.printer_model and model_matches(item.printer_model, printer)
    ]
    generic = [item for item in files if not item.printer_model]
    candidates = specific or generic
    return candidates[0] if candidates else None


def filament_matches(project: Project, printer: Printer) -> bool:
    """Whether any tool holds the project's material (and color)."""
    if not project.filament_type and not project.filament_color:
        return True
    for tool in printer.tools:
        if project.filament_type and normalized(project.filament_type) != normalized(
            tool["material"]
        ):
            continue
        if not project.filament_color or normalized(
            project.filament_color
        ) == normalized(tool["color"]):
            return True
    return False


async def dispatch(
    factory: SessionFactory,
    part_id: uuid.UUID,
    printer_id: uuid.UUID,
    file_id: uuid.UUID | None,
    actor: str | None,
    *,
    automatic: bool = False,
    base_url: str | None = None,
) -> uuid.UUID:
    """Reserve the printer, then send the plate's file and start printing."""
    async with factory() as session:
        part = await get_part(session, part_id)
        project = await get_project(session, part.project_id)
        printer = await printers.get_printer(session, printer_id)
        if not printer.is_active:
            raise DomainError(status_code=409, detail="Printer is decommissioned")
        if printer.is_held:
            raise DomainError(
                status_code=409, detail="Printer is held; release it first"
            )
        if project.status == "completed":
            raise DomainError(status_code=409, detail="Project is completed")
        files = (await _files(session, [part.id])).get(part.id, [])
        item = (
            next((f for f in files if f.id == file_id), None)
            if file_id
            else choose_file(files, printer)
        )
        if item is None:
            raise DomainError(
                status_code=422,
                detail="No print file of this part fits the printer"
                if not file_id
                else "The file is not attached to this part",
            )
        # Lock the printer row so concurrent dispatchers cannot both reserve it.
        await session.exec(
            update(Printer)
            .where(col(Printer.id) == printer_id)
            .values(updated_at=printer.updated_at)
        )
        if await _active_dispatches(session, printer_id=printer_id):
            raise DomainError(
                status_code=409, detail="Printer already has a production print"
            )
        record = Dispatch(
            part_id=part.id,
            printer_id=printer.id,
            file_id=item.id,
            filename=item.filename,
            parts_per_plate=item.parts_per_plate,
            automatic=automatic,
            actor=actor,
        )
        session.add(record)
        session.add(_log(printer.id, f"Dispatched {part.name}: {item.filename}", actor))
        await commit(session)
        dispatch_id, file_ref = record.id, item.id
    url = printer_settings().PRINT_FILES_PUBLIC_URL or base_url or last_base_url
    try:
        if not url:
            raise DomainError(
                status_code=409,
                detail="Set PRINT_FILES_PUBLIC_URL so agents can download print files",
            )
        await print_files.send_file(factory, printer_id, file_ref, True, url, actor)
    except DomainError as exc:
        await _fail(factory, dispatch_id, exc.detail)
        raise
    except Exception as exc:
        await _fail(factory, dispatch_id, type(exc).__name__)
        raise
    async with factory() as session:
        sent = await session.get(Dispatch, dispatch_id)
        if sent is None:
            return dispatch_id
        part = await get_part(session, sent.part_id)
        await _event(
            session,
            "production.dispatched",
            await get_project(session, part.project_id),
            part,
            await printers.get_printer(session, printer_id),
            sent,
            actor=actor,
        )
    return dispatch_id


async def _fail(factory: SessionFactory, dispatch_id: uuid.UUID, reason: str) -> None:
    async with factory() as session:
        record = await session.get(Dispatch, dispatch_id)
        if record is None or record.status != "sending":
            return
        record.status, record.error = "failed", reason[:1024]
        record.finished_at = get_datetime_utc()
        session.add(record)
        session.add(_log(record.printer_id, f"Dispatch failed: {reason}", None))
        await commit(session)
        part = await get_part(session, record.part_id)
        await _event(
            session,
            "production.dispatch_failed",
            await get_project(session, part.project_id),
            part,
            await printers.get_printer(session, record.printer_id),
            record,
            error=record.error,
        )


async def confirm(
    session: AsyncSession,
    dispatch_id: uuid.UUID,
    good_qty: int,
    release: bool,
    actor: str | None,
) -> dict[str, Any]:
    """Credit good parts of a finished plate and optionally release the printer.

    Also accepted while 'sending' or 'printing': print events can be missed while
    an agent is offline, and the operator signs off on what is on the plate.
    """
    record = await session.get(Dispatch, dispatch_id)
    if record is None:
        raise DomainError(status_code=404, detail="Dispatch not found")
    if record.status not in ACTIVE_DISPATCH:
        raise DomainError(status_code=409, detail="This print cannot be confirmed")
    if good_qty > record.parts_per_plate * 10:
        raise DomainError(status_code=422, detail="Good quantity is implausibly high")
    part = await get_part(session, record.part_id)
    printer = await printers.get_printer(session, record.printer_id)
    now = get_datetime_utc()
    record.status, record.good_qty, record.confirmed_at = "completed", good_qty, now
    record.finished_at = record.finished_at or now
    was_open = part.completed_qty < part.target_qty
    part.completed_qty += good_qty
    session.add_all([record, part])
    session.add(
        _log(
            printer.id,
            f"Confirmed {good_qty}/{record.parts_per_plate} good: {part.name}",
            actor,
        )
    )
    project_done = await _refresh_project_status(session, part.project_id)
    await commit(session)
    project = await get_project(session, part.project_id)
    await _event(
        session,
        "production.print_confirmed",
        project,
        part,
        printer,
        record,
        good_qty=good_qty,
        actor=actor,
    )
    if was_open and part.completed_qty >= part.target_qty:
        await _event(session, "production.part_completed", project, part, actor=actor)
    if project_done:
        await _event(session, "production.project_completed", project, actor=actor)
    if release and printer.is_held:
        await printer_log.change_operation(
            session, printer.id, "release", actor, f"After confirming {part.name}"
        )
    return await get_dispatch_view(session, dispatch_id)


async def cancel(
    session: AsyncSession, dispatch_id: uuid.UUID, actor: str | None
) -> dict[str, Any]:
    """Stop tracking a dispatch; the printer itself is not touched."""
    record = await session.get(Dispatch, dispatch_id)
    if record is None:
        raise DomainError(status_code=404, detail="Dispatch not found")
    if record.status not in ACTIVE_DISPATCH:
        raise DomainError(status_code=409, detail="Dispatch is already finished")
    record.status = "cancelled"
    record.finished_at = record.finished_at or get_datetime_utc()
    session.add(record)
    session.add(
        _log(record.printer_id, f"Dispatch cancelled: {record.filename}", actor)
    )
    await commit(session)
    return await get_dispatch_view(session, dispatch_id)


# Print lifecycle -----------------------------------------------------------


async def on_print_event(
    session: AsyncSession, name: str, data: domain_events.PrintEvent
) -> bool:
    """Advance the printer's dispatch from print events; returns True to hold it."""
    active = await _active_dispatches(session, printer_id=data.printer_id)
    if not active:
        return False
    record = active[0]
    basename = data.filename.rsplit("/", 1)[-1]
    if name == "printers.print_started":
        if record.status == "sending" and basename == record.filename:
            record.status, record.print_job_id = "printing", data.job_id
            session.add(record)
            await commit(session)
        return False
    if record.print_job_id != data.job_id or record.status != "printing":
        return False
    now = get_datetime_utc()
    record.finished_at = now
    if name == "printers.print_completed":
        record.status = "awaiting_confirmation"
        note = f"Confirm the result of {record.filename}"
    else:
        record.status = "failed" if name == "printers.print_failed" else "cancelled"
        record.error = data.message or data.state
        note = f"Print {record.status}: {record.filename}"
    session.add(record)
    await commit(session)
    part = await get_part(session, record.part_id)
    printer = await printers.get_printer(session, record.printer_id)
    if record.status == "awaiting_confirmation":
        await _event(
            session,
            "production.awaiting_confirmation",
            await get_project(session, part.project_id),
            part,
            printer,
            record,
        )
    else:
        await _event(
            session,
            "production.dispatch_failed",
            await get_project(session, part.project_id),
            part,
            printer,
            record,
            error=record.error,
        )
    if printer.is_active and not printer.is_held:
        await printer_log.change_operation(session, printer.id, "hold", None, note)
    return True


async def has_automatic_projects(session: AsyncSession) -> bool:
    return (
        await session.exec(
            select(Project.id)
            .where(Project.status == "active", Project.auto_dispatch == True)  # noqa: E712
            .limit(1)
        )
    ).first() is not None


async def plan(
    session: AsyncSession, live: dict[uuid.UUID, PrinterOverview]
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(part_id, printer_id) pairs for idle printers, highest priority first."""
    projects = (
        await session.exec(
            select(Project)
            .where(Project.status == "active", Project.auto_dispatch == True)  # noqa: E712
            .order_by(col(Project.priority), col(Project.created_at))
        )
    ).all()
    if not projects:
        return []
    # Due maintenance that holds the printer also blocks automatic dispatch,
    # even after a production confirmation released the printer.
    maintenance = await due_printers(session, holding_only=True)
    busy = {
        item.printer_id
        for item in (
            await session.exec(
                select(Dispatch).where(col(Dispatch.status).in_(ACTIVE_DISPATCH))
            )
        ).all()
    }
    candidates = [
        printer
        for printer in (
            await session.exec(
                select(Printer).where(
                    Printer.is_active == True,  # noqa: E712
                    Printer.is_held == False,  # noqa: E712
                )
            )
        ).all()
        if printer.id not in busy
        and printer.id not in maintenance
        and _idle(live.get(printer.id))
    ]
    parts = await _parts(session, [project.id for project in projects])
    remaining = {
        part["id"]: part["remaining_qty"] for rows in parts.values() for part in rows
    }
    plan = []
    for printer in sorted(candidates, key=lambda item: item.name):
        for project in projects:
            if project.printer_group and project.printer_group != printer.group:
                continue
            if not filament_matches(project, printer):
                continue
            match = next(
                (
                    part
                    for part in parts.get(project.id, [])
                    if remaining[part["id"]] > 0
                    and any(
                        model_matches(item["printer_model"], printer)
                        for item in part["files"]
                    )
                ),
                None,
            )
            if match is None:
                continue
            file = choose_file(
                [PrintFile.model_validate(item) for item in match["files"]], printer
            )
            remaining[match["id"]] -= file.parts_per_plate if file else 1
            plan.append((match["id"], printer.id))
            break
    return plan


def _idle(view: PrinterOverview | None) -> bool:
    return bool(
        view
        and view.connection == "online"
        and view.state in {"idle", "standby", "completed", "complete", "cancelled"}
    )

"""CSV export of printers, filaments, recorded prints and projects.

Files are UTF-8 with BOM (opens correctly in spreadsheet programs) and comma
separated. Text starting with a formula character is prefixed with `'` so
spreadsheets do not evaluate it. The printer export uses the columns of the CSV
import and never contains credentials.
"""

import csv
import io
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlmodel import col, select

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.history import jobs as print_jobs
from app.modules.printers.models import FilamentColor, FilamentType, Printer
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/printer-export",
    tags=["printers"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
FORMULA = ("=", "+", "-", "@", "\t", "\r")
CSV_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {}}, "description": "CSV file"}
}


def cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str) and value.startswith(FORMULA):
        return f"'{value}"
    return value


def to_csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) for value in row])
    return "\ufeff" + buffer.getvalue()


def csv_response(
    name: str, header: Sequence[str], rows: Iterable[Sequence[Any]]
) -> Response:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        to_csv(header, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.csv"'},
    )


def _hours(seconds: float | None) -> float | None:
    return seconds / 3600 if seconds is not None else None


@router.get(
    "/printers.csv",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=[Depends(get_current_active_superuser)],
)
async def export_printers(session: SessionDep) -> Response:
    """Printer inventory in the CSV import format (without credentials)."""
    printers = (await session.exec(select(Printer).order_by(col(Printer.name)))).all()
    header = (
        "name",
        "provider",
        "provider_variant",
        "model",
        "group",
        "url",
        "storage",
        "tool_count",
        "notes",
        "active",
        "held",
        "power_watts",
        "hourly_rate",
        "id",
    )
    rows = (
        (
            printer.name,
            printer.provider,
            printer.provider_variant,
            printer.model,
            printer.group,
            printer.provider_parms.get("url"),
            printer.provider_parms.get("storage"),
            printer.tool_count,
            printer.notes,
            printer.is_active,
            printer.is_held,
            printer.power_watts,
            printer.hourly_rate,
            printer.id,
        )
        for printer in printers
    )
    return csv_response("printers", header, rows)


@router.get(
    "/filaments.csv",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=[Depends(require_permission("printers:read"))],
)
async def export_filaments(session: SessionDep) -> Response:
    """Filament library: one row per color, types without colors included."""
    types = (
        await session.exec(select(FilamentType).order_by(col(FilamentType.name)))
    ).all()
    colors = (
        await session.exec(select(FilamentColor).order_by(col(FilamentColor.name)))
    ).all()
    by_type: dict[uuid.UUID, list[FilamentColor]] = {}
    for color in colors:
        by_type.setdefault(color.type_id, []).append(color)
    header = ("material", "color", "hex_color", "price_per_kg", "density")
    rows = []
    for item in types:
        for color in by_type.get(item.id) or [None]:  # type: ignore[list-item]
            rows.append(
                (
                    item.name,
                    color.name if color else None,
                    color.hex_color if color else None,
                    item.price_per_kg,
                    item.density,
                )
            )
    return csv_response("filaments", header, rows)


@router.get(
    "/print-jobs.csv",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=[Depends(require_permission("printers:details"))],
)
async def export_print_jobs(
    session: SessionDep,
    printer_id: uuid.UUID | None = None,
    group: Annotated[str | None, Query(max_length=128)] = None,
    state: Annotated[
        Literal["printing", "paused", "completed", "failed", "cancelled", "interrupted"]
        | None,
        Query(),
    ] = None,
    search: Annotated[str | None, Query(max_length=128)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Response:
    """Recorded prints with the filters of the print history, newest first."""
    jobs = await print_jobs.filtered_jobs(
        session,
        printer_id=printer_id,
        group=group,
        state=state,
        search=search,
        since=since,
        until=until,
    )
    header = (
        "started_at",
        "finished_at",
        "printer",
        "filename",
        "state",
        "print_hours",
        "estimated_hours",
        "progress",
        "filament_mm",
        "material_g",
        "energy_kwh",
        "energy_source",
        "material_cost",
        "energy_cost",
        "machine_cost",
        "total_cost",
        "currency",
        "message",
        "printer_id",
        "id",
    )
    rows = []
    for job, printer_name in jobs:
        cost = job.cost or {}
        rows.append(
            (
                job.started_at,
                job.finished_at,
                printer_name,
                job.filename,
                job.state,
                _hours(job.print_duration),
                _hours(job.estimated_duration),
                job.progress,
                job.filament_used_mm,
                cost.get("material_g"),
                cost.get("energy_kwh", job.energy_kwh),
                cost.get("energy_source"),
                cost.get("material"),
                cost.get("energy"),
                cost.get("machine"),
                cost.get("total"),
                cost.get("currency"),
                job.message,
                job.printer_id,
                job.id,
            )
        )
    return csv_response("print-jobs", header, rows)


@router.get(
    "/projects.csv",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=[Depends(require_permission("printers:read"))],
)
async def export_projects(session: SessionDep) -> Response:
    """Production projects, one row per part, with quantities and costs."""
    from app.modules.production.models import Project
    from app.modules.production.service import parts_with_costs

    projects = (
        await session.exec(
            select(Project).order_by(col(Project.priority), col(Project.created_at))
        )
    ).all()
    parts = await parts_with_costs(session, [project.id for project in projects])
    header = (
        "project",
        "status",
        "priority",
        "printer_group",
        "filament_type",
        "filament_color",
        "part",
        "target_qty",
        "completed_qty",
        "in_progress_qty",
        "good_qty",
        "estimated_unit_cost",
        "actual_cost",
        "unit_cost",
        "currency",
        "project_id",
    )
    rows = []
    for project in projects:
        for part in parts.get(project.id) or [{}]:
            rows.append(
                (
                    project.name,
                    project.status,
                    project.priority,
                    project.printer_group,
                    project.filament_type,
                    project.filament_color,
                    part.get("name"),
                    part.get("target_qty"),
                    part.get("completed_qty"),
                    part.get("in_progress_qty"),
                    part.get("good_qty"),
                    part.get("estimated_unit_cost"),
                    part.get("actual_cost"),
                    part.get("unit_cost"),
                    part.get("currency"),
                    project.id,
                )
            )
    return csv_response("projects", header, rows)

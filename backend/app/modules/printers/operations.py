"""Recorded print history, printer log and operator actions.

Reading requires printers:read and printers:details. Actions (hold/release,
decommission/recommission, notes, pause/resume/cancel) require printers:operate.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.printers import history_import, importer, print_files, service
from app.modules.printers.inventory import router as inventory
from app.modules.printers.schemas import (
    LoadedFilamentInput,
    PrinterGroup,
    PrinterLogEntryPublic,
    PrinterLogPublic,
    PrinterNoteInput,
    PrinterOperationInput,
    PrinterPublic,
    PrintJobsOverview,
    PrintJobsPublic,
    SendFileInput,
)
from app.modules.printers.wire import PrinterSpeedRequest, PrinterTemperatureRequest
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

router = APIRouter(
    prefix="/printer-dashboard",
    tags=["printers"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
Details = Annotated[User, Depends(require_permission("printers:details"))]
Operator = Annotated[User, Depends(require_permission("printers:operate"))]


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/groups", response_model=list[PrinterGroup])
async def list_groups(session: SessionDep) -> Any:
    """Printer groups in use, with printer and active counts."""
    return await importer.list_groups(session)


@router.get("/jobs", response_model=PrintJobsOverview)
async def list_all_print_jobs(
    session: SessionDep,
    _user: Details,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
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
) -> Any:
    """Recorded prints of all printers, newest first, with totals of the filter."""
    return await service.list_all_jobs(
        session,
        skip,
        limit,
        printer_id=printer_id,
        group=group,
        state=state,
        search=search,
        since=since,
        until=until,
    )


@router.get("/{printer_id}/jobs", response_model=PrintJobsPublic)
async def list_print_jobs(
    printer_id: uuid.UUID,
    session: SessionDep,
    _user: Details,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """Prints recorded from live state reports, newest first."""
    return await domain_call(service.list_print_jobs(session, printer_id, skip, limit))


@router.get("/{printer_id}/log", response_model=PrinterLogPublic)
async def list_log(
    printer_id: uuid.UUID,
    session: SessionDep,
    _user: Details,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """Operator notes and actions, newest first."""
    return await domain_call(service.list_log(session, printer_id, skip, limit))


@router.post("/{printer_id}/log", response_model=PrinterLogEntryPublic, status_code=201)
async def add_note(
    printer_id: uuid.UUID, body: PrinterNoteInput, session: SessionDep, user: Operator
) -> Any:
    return await domain_call(
        service.add_note(session, printer_id, body.note, user.email)
    )


@router.post("/{printer_id}/operations/{action}", response_model=PrinterPublic)
async def change_operation(
    printer_id: uuid.UUID,
    action: Literal["decommission", "recommission", "hold", "release"],
    session: SessionDep,
    user: Operator,
    body: PrinterOperationInput | None = None,
) -> Any:
    """Change operational state; the inventory version is not changed."""
    return await domain_call(
        service.change_operation(
            session, printer_id, action, user.email, body.note if body else None
        )
    )


@router.post("/{printer_id}/control/{action}", response_model=Message)
async def control(
    printer_id: uuid.UUID,
    action: Literal["pause", "resume", "cancel"],
    request: Request,
    user: Operator,
) -> Message:
    """Pause, resume or cancel the current print via the assigned agent.

    Requires <provider>.<action> in the agent instance's allowed_actions.
    """
    await domain_call(
        service.send_control(
            request.app.state.module_session_factory, printer_id, action, user.email
        )
    )
    return Message(message=f"Printer {action} sent")


@router.post("/{printer_id}/home", response_model=Message)
async def home(printer_id: uuid.UUID, request: Request, user: Operator) -> Message:
    """Home all axes (not while printing). Requires <provider>.home."""
    await domain_call(
        service.send_motion(
            request.app.state.module_session_factory,
            printer_id,
            "home",
            {},
            "Home axes",
            user.email,
        )
    )
    return Message(message="Homing sent")


@router.post("/{printer_id}/temperature", response_model=Message)
async def set_temperature(
    printer_id: uuid.UUID,
    body: PrinterTemperatureRequest,
    request: Request,
    user: Operator,
) -> Message:
    """Set the nozzle (per tool) or bed target; 0 turns the heater off.

    Requires <provider>.temperature.
    """
    heater = "Bed" if body.heater == "bed" else f"Nozzle T{body.tool}"
    await domain_call(
        service.send_motion(
            request.app.state.module_session_factory,
            printer_id,
            "temperature",
            body.model_dump(),
            f"{heater} target {body.target:g} °C",
            user.email,
        )
    )
    return Message(message=f"{heater} target set")


@router.post("/{printer_id}/speed", response_model=Message)
async def set_speed(
    printer_id: uuid.UUID,
    body: PrinterSpeedRequest,
    request: Request,
    user: Operator,
) -> Message:
    """Set the print speed factor in percent. Requires <provider>.speed."""
    await domain_call(
        service.send_motion(
            request.app.state.module_session_factory,
            printer_id,
            "speed",
            body.model_dump(),
            f"Speed {body.percent} %",
            user.email,
        )
    )
    return Message(message="Speed set")


@router.post(
    "/{printer_id}/history/import", response_model=history_import.HistoryImportResult
)
async def import_history(
    printer_id: uuid.UUID, request: Request, user: Operator
) -> history_import.HistoryImportResult:
    """Store the printer's own job history (Moonraker) as recorded prints.

    Already recorded prints are linked, not duplicated; imported prints are
    not booked to the spool inventory. Requires <provider>.history in the agent
    instance's allowed_actions.
    """
    return await domain_call(
        history_import.import_history(
            request.app.state.module_session_factory, printer_id, user.email
        )
    )


@router.put("/{printer_id}/material", response_model=PrinterPublic)
async def set_material(
    printer_id: uuid.UUID,
    body: LoadedFilamentInput,
    session: SessionDep,
    user: Operator,
) -> Any:
    """Set or clear the loaded filament (names from the filament library)."""
    return await domain_call(
        service.set_loaded_filament(
            session,
            printer_id,
            body.material,
            body.color,
            user.email,
            body.tool,
            body.profile_id if "profile_id" in body.model_fields_set else "keep",
        )
    )


@router.post("/{printer_id}/print", response_model=Message)
async def send_file(
    printer_id: uuid.UUID,
    body: SendFileInput,
    request: Request,
    user: Operator,
) -> Message:
    """Upload a print file to the printer and optionally start it.

    Waits for the agent (PRINT_SEND_TIMEOUT_SECONDS). Requires
    <provider>.print_file in the agent instance's allowed_actions.
    """
    await domain_call(
        print_files.send_file(
            request.app.state.module_session_factory,
            printer_id,
            body.file_id,
            body.start,
            str(request.base_url),
            user.email,
        )
    )
    return Message(message="Print started" if body.start else "File uploaded")


@router.put("/{printer_id}/spool", response_model=PrinterPublic)
async def set_spool(
    printer_id: uuid.UUID,
    body: inventory.SpoolInput,
    session: SessionDep,
    user: Operator,
) -> Any:
    """Assign the inventory spool (Spoolman/FilaMan) that receives a tool's usage."""
    return await domain_call(
        inventory.assign_spool(
            session, printer_id, body.spool_id, user.email, body.tool
        )
    )

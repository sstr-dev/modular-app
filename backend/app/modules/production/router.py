"""Production API. Reading needs printers:read; changes need printers:operate."""

import uuid
from datetime import UTC
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.printers.dashboard import overview
from app.modules.production import service
from app.modules.production.projection import Schedule, project_schedule
from app.modules.production.schemas import (
    ConfirmInput,
    DispatchesPublic,
    DispatchInput,
    DispatchPublic,
    DispatchRunResult,
    PartCreate,
    PartUpdate,
    ProjectCreate,
    ProjectDetail,
    ProjectsPublic,
    ProjectStatus,
    ProjectUpdate,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

router = APIRouter(
    prefix="/production",
    tags=["production"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
Operator = Annotated[User, Depends(require_permission("printers:operate"))]


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def remember(request: Request) -> None:
    # Automatic dispatch reuses the address operators reach the backend with.
    service.last_base_url = str(request.base_url)


@router.get("/projects", response_model=ProjectsPublic)
async def list_projects(
    session: SessionDep,
    status: ProjectStatus | None = None,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Any:
    """Projects by priority with part totals."""
    return await service.list_projects(session, status, skip, limit)


@router.post("/projects", response_model=ProjectDetail, status_code=201)
async def create_project(
    body: ProjectCreate, session: SessionDep, _user: Operator
) -> Any:
    return await domain_call(service.create_project(session, body))


@router.get("/projects/{project_id}", response_model=ProjectDetail)
async def get_project(project_id: uuid.UUID, session: SessionDep) -> Any:
    return await domain_call(service.project_detail(session, project_id))


@router.put("/projects/{project_id}", response_model=ProjectDetail)
async def update_project(
    project_id: uuid.UUID,
    body: ProjectUpdate,
    session: SessionDep,
    _user: Operator,
    request: Request,
) -> Any:
    remember(request)
    result = await domain_call(service.update_project(session, project_id, body))
    _trigger(request)
    return result


@router.delete("/projects/{project_id}", response_model=Message)
async def delete_project(
    project_id: uuid.UUID, session: SessionDep, _user: Operator
) -> Message:
    await domain_call(service.delete_project(session, project_id))
    return Message(message="Project deleted")


@router.post(
    "/projects/{project_id}/parts", response_model=ProjectDetail, status_code=201
)
async def create_part(
    project_id: uuid.UUID,
    body: PartCreate,
    session: SessionDep,
    _user: Operator,
    request: Request,
) -> Any:
    remember(request)
    result = await domain_call(service.create_part(session, project_id, body))
    _trigger(request)
    return result


@router.put("/parts/{part_id}", response_model=ProjectDetail)
async def update_part(
    part_id: uuid.UUID,
    body: PartUpdate,
    session: SessionDep,
    _user: Operator,
    request: Request,
) -> Any:
    remember(request)
    result = await domain_call(service.update_part(session, part_id, body))
    _trigger(request)
    return result


@router.delete("/parts/{part_id}", response_model=ProjectDetail)
async def delete_part(part_id: uuid.UUID, session: SessionDep, _user: Operator) -> Any:
    return await domain_call(service.delete_part(session, part_id))


@router.post("/parts/{part_id}/dispatch", response_model=DispatchPublic)
async def dispatch_part(
    part_id: uuid.UUID,
    body: DispatchInput,
    session: SessionDep,
    user: Operator,
    request: Request,
) -> Any:
    """Send one plate of the part to a printer and start it (waits for the agent)."""
    remember(request)
    dispatch_id = await domain_call(
        service.dispatch(
            request.app.state.module_session_factory,
            part_id,
            body.printer_id,
            body.file_id,
            user.email,
            base_url=str(request.base_url),
        )
    )
    return await service.get_dispatch_view(session, dispatch_id)


@router.get("/dispatches", response_model=DispatchesPublic)
async def list_dispatches(
    session: SessionDep,
    project_id: uuid.UUID | None = None,
    printer_id: uuid.UUID | None = None,
    active: bool = False,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """Dispatched plates, newest first; active=true limits to unfinished ones."""
    return await service.list_dispatches(
        session,
        project_id=project_id,
        printer_id=printer_id,
        active=active,
        skip=skip,
        limit=limit,
    )


@router.post("/dispatches/{dispatch_id}/confirm", response_model=DispatchPublic)
async def confirm_dispatch(
    dispatch_id: uuid.UUID,
    body: ConfirmInput,
    session: SessionDep,
    user: Operator,
    request: Request,
) -> Any:
    """Credit good parts and, by default, release the printer for the next plate."""
    remember(request)
    return await domain_call(
        service.confirm(session, dispatch_id, body.good_qty, body.release, user.email)
    )


@router.post("/dispatches/{dispatch_id}/cancel", response_model=DispatchPublic)
async def cancel_dispatch(
    dispatch_id: uuid.UUID, session: SessionDep, user: Operator
) -> Any:
    """Stop tracking a plate; does not stop the printer (use print control)."""
    return await domain_call(service.cancel(session, dispatch_id, user.email))


@router.post("/run", response_model=DispatchRunResult)
async def run_dispatcher(_user: Operator, request: Request) -> Any:
    """Fill idle printers now instead of waiting for the next sweep."""
    remember(request)
    runner = getattr(request.app.state, "production_runner", None)
    return {"dispatched": await runner.run() if runner else 0}


def _trigger(request: Request) -> None:
    runner = getattr(request.app.state, "production_runner", None)
    if runner:
        runner.trigger()


@router.get("/schedule", response_model=Schedule)
async def schedule(
    session: SessionDep,
    hours: Annotated[int, Query(ge=1, le=168)] = 48,
) -> Any:
    """Projected plates per printer for automatic-dispatch projects (prediction only)."""
    board = await overview(session, 0, 1000, None, None, False)
    return await project_schedule(
        session,
        {view.id: view for view in board.data},
        get_datetime_utc().astimezone(UTC),
        hours,
    )

"""Maintenance tasks of printers and assets.

Reading follows the subject: printers:read + printers:details for printer
tasks, assets:read for asset tasks. `maintenance:manage` creates, changes and
deletes tasks; `maintenance:perform` marks them done (releasing a held printer
at the same time also needs printers:operate).
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import col, select

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import CurrentUser
from app.modules.maintenance import service, templates
from app.modules.maintenance.models import MaintenanceTask, MaintenanceTemplate
from app.modules.maintenance.service import (
    MaintenanceDoneInput,
    MaintenanceOverviewItem,
    MaintenanceTaskFields,
    MaintenanceTaskPublic,
    Status,
    SubjectKind,
)
from app.modules.maintenance.templates import (
    MaintenanceApplyInput,
    MaintenanceApplyResult,
    MaintenanceCopyInput,
    MaintenanceTemplateFields,
    MaintenanceTemplatePublic,
)
from app.modules.rbac.dependencies import PermissionKeysDep
from app.modules.users.models import User

router = APIRouter(
    prefix="/maintenance",
    tags=["maintenance"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)

READ: dict[SubjectKind, tuple[str, ...]] = {
    "printer": ("printers:read", "printers:details"),
    "asset": ("assets:read",),
}


def allowed(user: User, keys: frozenset[str], *permissions: str) -> bool:
    return user.is_superuser or all(key in keys for key in permissions)


def require(user: User, keys: frozenset[str], *permissions: str) -> None:
    if not allowed(user, keys, *permissions):
        raise HTTPException(
            status_code=403, detail="The user doesn't have the required permission"
        )


async def task_for(
    task_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> MaintenanceTask:
    """Load a task the user may see (read permission of its subject)."""
    task = await service.get_task(session, task_id)
    require(user, keys, *READ[service.subject_kind(task)])
    return task


TaskDep = Annotated[MaintenanceTask, Depends(task_for)]


@router.get(
    "/tasks",
    response_model=list[MaintenanceOverviewItem],
    summary="List maintenance tasks of all printers and assets",
)
async def list_maintenance_overview(
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
    status: Annotated[list[Status] | None, Query()] = None,
    kind: Annotated[list[SubjectKind] | None, Query()] = None,
) -> Any:
    """Tasks of active printers and of assets in use, most urgent first.

    `status` defaults to `due` and `soon`. Only subjects the user may read are
    included (printers:read + printers:details, assets:read); retired and
    disposed assets and inactive printers are left out.
    """
    kinds = [
        name
        for name in (kind or ["printer", "asset"])
        if allowed(user, keys, *READ[name])
    ]
    return await service.overview(session, kinds, status or ["due", "soon"])


@router.get(
    "/printers/{printer_id}/tasks",
    response_model=list[MaintenanceTaskPublic],
    summary="List a printer's maintenance tasks",
)
async def list_printer_maintenance(
    printer_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Tasks with their due state, most urgent first."""
    require(user, keys, *READ["printer"])
    return await service.list_tasks(session, "printer", printer_id)


@router.get(
    "/printers/{printer_id}/linked-tasks",
    response_model=list[MaintenanceOverviewItem],
    summary="List maintenance tasks of the asset linked to a printer",
)
async def list_printer_linked_maintenance(
    printer_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Tasks of the asset the printer is recorded as (empty without a link or
    without assets:read), most urgent first."""
    require(user, keys, *READ["printer"])
    if not allowed(user, keys, *READ["asset"]):
        return []
    return await service.linked_tasks(session, "printer", printer_id)


@router.post(
    "/printers/{printer_id}/tasks",
    response_model=MaintenanceTaskPublic,
    status_code=201,
    summary="Add a printer maintenance task",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_printer_maintenance(
    printer_id: uuid.UUID,
    body: MaintenanceTaskFields,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Recurring task, due after print hours and/or days."""
    require(user, keys, *READ["printer"], "maintenance:manage")
    return await service.create_task(session, "printer", printer_id, body)


@router.get(
    "/assets/{asset_id}/tasks",
    response_model=list[MaintenanceTaskPublic],
    summary="List an asset's maintenance tasks",
)
async def list_asset_maintenance(
    asset_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Tasks with their due state, most urgent first."""
    require(user, keys, *READ["asset"])
    return await service.list_tasks(session, "asset", asset_id)


@router.get(
    "/assets/{asset_id}/linked-tasks",
    response_model=list[MaintenanceOverviewItem],
    summary="List maintenance tasks of the printers linked to an asset",
)
async def list_asset_linked_maintenance(
    asset_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Tasks of the printer recorded as this asset (empty without a link or
    without printers:read + printers:details), most urgent first."""
    require(user, keys, *READ["asset"])
    if not allowed(user, keys, *READ["printer"]):
        return []
    return await service.linked_tasks(session, "asset", asset_id)


@router.post(
    "/assets/{asset_id}/tasks",
    response_model=MaintenanceTaskPublic,
    status_code=201,
    summary="Add an asset maintenance task",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_asset_maintenance(
    asset_id: uuid.UUID,
    body: MaintenanceTaskFields,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Recurring task, due after days (print hours apply to printers only)."""
    require(user, keys, *READ["asset"], "maintenance:manage")
    return await service.create_task(session, "asset", asset_id, body)


@router.put(
    "/tasks/{task_id}",
    response_model=MaintenanceTaskPublic,
    summary="Change a maintenance task",
    responses={422: {"model": ErrorResponse}},
)
async def update_maintenance_task(
    task: TaskDep,
    body: MaintenanceTaskFields,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Replace the task's fields; a missing last_done_at keeps the current one."""
    require(user, keys, "maintenance:manage")
    return await service.update_task(session, task, body)


@router.delete(
    "/tasks/{task_id}",
    response_model=Message,
    summary="Delete a maintenance task",
)
async def delete_maintenance_task(
    task: TaskDep,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Message:
    """Delete the task; earlier entries stay in the printer log or asset history."""
    require(user, keys, "maintenance:manage")
    await service.delete_task(session, task)
    return Message(message="Maintenance task deleted")


@router.post(
    "/tasks/{task_id}/done",
    response_model=MaintenanceTaskPublic,
    summary="Mark a maintenance task done",
    responses={409: {"model": ErrorResponse}},
)
async def complete_maintenance_task(
    task: TaskDep,
    body: MaintenanceDoneInput,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Restart the task's intervals now and record it.

    Printers get a `maintenance` log entry, assets a `maintenance` history
    event. With `release`, a held printer is released as well.
    """
    require(user, keys, "maintenance:perform")
    return await service.complete_task(
        session,
        task,
        body,
        user,
        may_release=allowed(user, keys, "printers:operate"),
    )


# Copying and templates (maintenance:manage)


@router.post(
    "/tasks/copy",
    response_model=MaintenanceApplyResult,
    summary="Copy maintenance tasks to other printers or assets",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def copy_maintenance_tasks(
    body: MaintenanceCopyInput,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Add copies of the tasks to every target, counting from now.

    A target that has a task of the same name keeps it (counted as skipped).
    Print hours and holding can only be copied to printers.
    """
    require(user, keys, "maintenance:manage", *READ[body.targets.kind])
    sources = (
        await session.exec(
            select(MaintenanceTask).where(col(MaintenanceTask.id).in_(body.task_ids))
        )
    ).all()
    for kind in templates.source_kinds(sources):
        require(user, keys, *READ[kind])
    _sources, result = await templates.copy_tasks(session, body)
    return result


@router.get(
    "/templates",
    response_model=list[MaintenanceTemplatePublic],
    summary="List maintenance templates",
)
async def list_maintenance_templates(
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
    kind: SubjectKind | None = None,
) -> Any:
    """Templates for printers and assets, by kind and name."""
    require(user, keys, "maintenance:manage")
    return await templates.list_templates(session, kind)


@router.post(
    "/templates",
    response_model=MaintenanceTemplatePublic,
    status_code=201,
    summary="Create a maintenance template",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_maintenance_template(
    body: MaintenanceTemplateFields,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Named set of tasks for printers or assets (names unique per kind)."""
    require(user, keys, "maintenance:manage")
    return await templates.create_template(session, body)


async def template_for(
    template_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> MaintenanceTemplate:
    require(user, keys, "maintenance:manage")
    return await templates.get_template(session, template_id)


TemplateDep = Annotated[MaintenanceTemplate, Depends(template_for)]


@router.put(
    "/templates/{template_id}",
    response_model=MaintenanceTemplatePublic,
    summary="Replace a maintenance template",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def update_maintenance_template(
    template: TemplateDep,
    body: MaintenanceTemplateFields,
    session: SessionDep,
) -> Any:
    """Replace name and tasks; tasks added earlier stay unchanged."""
    return await templates.update_template(session, template, body)


@router.delete(
    "/templates/{template_id}",
    response_model=Message,
    summary="Delete a maintenance template",
)
async def delete_maintenance_template(
    template: TemplateDep, session: SessionDep
) -> Message:
    """Delete the template; tasks added from it stay."""
    await templates.delete_template(session, template)
    return Message(message="Maintenance template deleted")


@router.post(
    "/templates/{template_id}/apply",
    response_model=MaintenanceApplyResult,
    summary="Add a template's tasks to printers or assets",
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def apply_maintenance_template(
    template: TemplateDep,
    body: MaintenanceApplyInput,
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Add the tasks to every printer or asset, counting from now; tasks
    whose name a target already has are skipped."""
    require(user, keys, *READ["printer" if template.kind == "printer" else "asset"])
    return await templates.apply_template(session, template, body)

"""Catalog and job API. Publication happens after durable job creation."""

from asyncio import to_thread
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from kombu.exceptions import OperationalError

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.apps import launch, service
from app.modules.apps.schemas import (
    ApplicationCreate,
    ApplicationJobCreate,
    ApplicationJobPublic,
    ApplicationJobsPublic,
    ApplicationLaunch,
    ApplicationMenu,
    ApplicationPublic,
    ApplicationSessionPublic,
    ApplicationSessionRenew,
    ApplicationsPublic,
    ApplicationUpdate,
)
from app.modules.apps.tasks import TASK_NAME
from app.modules.auth.dependencies import CurrentUser, get_client_ip
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/apps",
    tags=["apps"],
    responses={
        403: {"model": ErrorResponse, "description": "Required permission missing"},
        404: {"model": ErrorResponse, "description": "Application or job not found"},
        409: {
            "model": ErrorResponse,
            "description": "Conflicting record or active job",
        },
        503: {
            "model": ErrorResponse,
            "description": "Job persisted but broker publication failed",
        },
    },
)
ManageApps = Annotated[Any, Depends(require_permission("apps:manage"))]


async def publish(job_id: str) -> None:
    # Lazy worker import avoids initializing Celery while importing HTTP routes.
    from app.workers.celery_app import celery_app

    try:
        await to_thread(celery_app.send_task, TASK_NAME, args=[job_id], task_id=job_id)
    except (OperationalError, OSError) as exc:
        # Delivery may have succeeded. Leave the job queued/active and allow re-publication
        # of the same ID; an atomic worker claim suppresses duplicate deliveries.
        raise HTTPException(
            status_code=503,
            detail=f"Job {job_id} persisted; retry publication through its dispatch endpoint",
        ) from exc


@router.get(
    "/",
    response_model=ApplicationsPublic,
    dependencies=[Depends(require_permission("apps:read"))],
)
async def read_applications(
    session: SessionDep,
    current_user: CurrentUser,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    """List enabled, launchable apps; app managers can also see disabled records."""
    return await service.list_applications(session, current_user, skip, limit)


@router.get(
    "/menu",
    response_model=ApplicationMenu,
    dependencies=[Depends(require_permission("apps:read"))],
)
async def read_menu(
    session: SessionDep,
    current_user: CurrentUser,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    """Enabled apps with explicit launch rights, including apps:launch:*; no manager bypass."""
    return await launch.menu(session, current_user, skip, limit)


@router.post("/{app_id}/launch", response_model=ApplicationLaunch)
async def launch_application(
    app_id: str, session: SessionDep, current_user: CurrentUser, _request: Request
) -> Any:
    try:
        result = await launch.issue(session, current_user, app_id)
        # service.stage_audit(
        #    session,
        #    "apps.launch",
        #    app_id,
        #    actor=current_user.email,
        #    client_ip=get_client_ip(_request),
        # )
        if (
            session.new
            or session.deleted
            or any(session.is_modified(obj) for obj in session.dirty)
        ):
            await session.commit()
        return result
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/{app_id}/session/renew", response_model=ApplicationSessionPublic)
async def renew_application_session(
    app_id: str,
    body: ApplicationSessionRenew,
    session: SessionDep,
    current_user: CurrentUser,
) -> ApplicationSessionPublic:
    """Extend only the authenticated owner's live session without changing its URL."""
    try:
        expires = await launch.renew(session, current_user, app_id, body.session_token)
        return ApplicationSessionPublic(expires_at=expires)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/{app_id}/content/{ticket}/{asset_path:path}", include_in_schema=False)
async def application_asset(
    app_id: str, ticket: str, asset_path: str, session: SessionDep
) -> FileResponse:
    """An app/user/release-scoped ticket; normal login tokens are never accepted here."""
    try:
        path, trusted_content = await launch.asset(session, app_id, ticket, asset_path)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return application_file(path, trusted_content)


@router.get("/{app_id}/public/{asset_path:path}", include_in_schema=False)
async def public_application_asset(
    app_id: str, asset_path: str, session: SessionDep
) -> FileResponse:
    """Serve only explicitly public, enabled, installed apps without a session."""
    try:
        path, trusted_content = await launch.public_asset(session, app_id, asset_path)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return application_file(path, trusted_content)


def application_file(path: Path, trusted_content: bool) -> FileResponse:
    return FileResponse(
        path,
        headers={
            "Content-Security-Policy": (
                "sandbox allow-scripts allow-forms allow-downloads"
                + (" allow-same-origin" if trusted_content else "")
                + "; base-uri 'none'"
            ),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.delete("/{app_id}", response_model=Message)
async def delete_application(
    app_id: str, session: SessionDep, _manager: ManageApps, request: Request
) -> Message:
    """Delete idle apps, their launch assignments and captured release files."""
    try:
        cleaned = await service.delete_application(
            session, app_id, actor=_manager.email, client_ip=get_client_ip(request)
        )
        return Message(
            message="Application deleted"
            if cleaned
            else "Application deleted; some release files require manual cleanup"
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/", response_model=ApplicationPublic, status_code=201)
async def create_application(
    session: SessionDep, _manager: ManageApps, body: ApplicationCreate, request: Request
) -> Any:
    """Create an app and its launch permission in one transaction."""
    try:
        return await service.create_application(
            session, body, actor=_manager.email, client_ip=get_client_ip(request)
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch("/{app_id}", response_model=ApplicationPublic)
async def update_application(
    app_id: str,
    session: SessionDep,
    _manager: ManageApps,
    body: ApplicationUpdate,
    request: Request,
) -> Any:
    """Update idle app configuration; the slug and release state are read-only."""
    try:
        return await service.update_application(
            session,
            app_id,
            body,
            actor=_manager.email,
            client_ip=get_client_ip(request),
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/{app_id}/jobs", response_model=ApplicationJobPublic, status_code=202)
async def create_job(
    app_id: str,
    session: SessionDep,
    _manager: ManageApps,
    body: ApplicationJobCreate,
    request: Request,
) -> Any:
    """Queue install, update, check or rollback. Upload installations use /upload."""
    try:
        job = await service.create_job(
            session,
            app_id,
            body.operation,
            actor=_manager.email,
            client_ip=get_client_ip(request),
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    await publish(job.id)
    return job


@router.post("/{app_id}/upload", response_model=ApplicationJobPublic, status_code=202)
async def upload_application(
    app_id: str,
    session: SessionDep,
    _manager: ManageApps,
    archive: UploadFile,
    request: Request,
) -> Any:
    """Queue installation of a ZIP archive; never execute uploaded server code."""
    name = None
    try:
        await service.get_application(session, app_id)
        name = await to_thread(service.stage_upload, archive.file)
        job = await service.create_job(
            session,
            app_id,
            "install",
            name,
            actor=_manager.email,
            client_ip=get_client_ip(request),
        )
    except DomainError as exc:
        if name:
            await to_thread(service.archive_path(name).unlink, missing_ok=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    finally:
        await archive.close()
    await publish(job.id)
    return job


@router.get("/{app_id}/jobs", response_model=ApplicationJobsPublic)
async def read_jobs(
    app_id: str,
    session: SessionDep,
    _manager: ManageApps,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    try:
        return await service.list_jobs(session, app_id, skip, limit)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/{app_id}/jobs/{job_id}", response_model=ApplicationJobPublic)
async def read_job(
    app_id: str, job_id: str, session: SessionDep, _manager: ManageApps
) -> Any:
    try:
        return await service.get_job(session, app_id, job_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/{app_id}/jobs/{job_id}/dispatch",
    response_model=ApplicationJobPublic,
    status_code=202,
)
async def dispatch_job(
    app_id: str,
    job_id: str,
    session: SessionDep,
    _manager: ManageApps,
    request: Request,
) -> Any:
    """Re-publish a queued job after broker recovery; running jobs are never restarted."""
    try:
        job = await service.get_job(session, app_id, job_id)
        if job.status != "queued":
            raise DomainError(
                status_code=409, detail="Only queued jobs can be dispatched"
            )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    service.stage_audit(
        session,
        "apps.dispatch.requested",
        app_id,
        actor=_manager.email,
        client_ip=get_client_ip(request),
        job_id=job.id,
    )
    await session.commit()
    await publish(job.id)
    return job

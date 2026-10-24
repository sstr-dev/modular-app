"""Superuser monitoring, cooperative cancellation and authenticated live events."""

from collections.abc import AsyncIterator
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError

from app.core import events
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth import dependencies as auth
from app.modules.workers import service, store
from app.modules.workers.schemas import (
    RevokeTask,
    TaskState,
    WorkersPublic,
    WorkerTask,
    WorkerTasksPublic,
)
from app.workers.config import get_settings

router = APIRouter(
    prefix="/workers",
    tags=["workers"],
    responses={
        403: {"model": ErrorResponse, "description": "Superuser required"},
        503: {"model": ErrorResponse, "description": "Worker monitoring unavailable"},
    },
)
superuser = [Depends(auth.get_current_active_superuser)]


@router.get(
    "/", dependencies=superuser, summary="Read worker registrations and lease status"
)
def read_workers() -> WorkersPublic:
    try:
        return service.read_workers()
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/tasks", dependencies=superuser, summary="Read expiring task metadata")
def read_tasks(
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    state: TaskState | None = None,
) -> WorkerTasksPublic:
    """No task arguments/results or SQL history; unknown means lease lost, not failed."""
    try:
        return service.read_tasks(skip, limit, state)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/tasks/{task_id}", dependencies=superuser, response_model=WorkerTask)
def read_task(task_id: str) -> WorkerTask:
    """Read a task independently of the current list page or status filter."""
    try:
        return service.read_task(task_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/revoke",
    dependencies=superuser,
    summary="Cancel pending work or request a safe application-job stop",
    responses={
        404: {"model": ErrorResponse, "description": "Task record missing or expired"},
        409: {
            "model": ErrorResponse,
            "description": "Finished task or unsupported cancellation",
        },
    },
)
async def revoke_task(
    body: RevokeTask,
    session: SessionDep,
    current_user: auth.CurrentUser,
    request: Request,
) -> Message:
    try:
        return Message(
            message=await service.revoke_task(
                session,
                body.worker,
                body.task_id,
                actor=current_user.email,
                client_ip=auth.get_client_ip(request),
            )
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


async def authorize_events(
    request: Request, token: auth.TokenDep, api_key: auth.ApiKeyDep
) -> None:
    # Close the authentication transaction BEFORE streaming. Reconnect every minute
    # rechecks token expiry, active status and superuser rights with the usual logic.
    async with request.app.state.module_session_factory() as session:
        user = await auth.get_current_user(session, request, token, api_key)
        await auth.get_current_active_superuser(user)


@router.get(
    "/events",
    dependencies=[Depends(authorize_events)],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
    summary="Subscribe to worker/task invalidations (reconnect after 60 seconds)",
)
async def worker_events() -> StreamingResponse:
    stream = events.subscribe(get_settings().tracking_url, store.key("events"))
    try:
        await anext(stream)
    except (RedisError, OSError, TimeoutError) as exc:
        await stream.aclose()
        raise HTTPException(status_code=503, detail="Live events unavailable") from exc

    async def body() -> AsyncIterator[str]:
        heartbeat = monotonic()
        try:
            yield "event: ready\ndata: ready\n\n"
            async for topic in stream:
                if topic:
                    yield f"event: change\ndata: {topic}\n\n"
                elif monotonic() - heartbeat >= 10:
                    yield ": heartbeat\n\n"
                    heartbeat = monotonic()
        except RedisError, OSError, TimeoutError:
            yield "event: unavailable\ndata: unavailable\n\n"
        finally:
            await stream.aclose()

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

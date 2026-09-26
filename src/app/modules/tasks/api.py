"""Thin HTTP adapters for task services."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.websocket.rpc import websocket_handler
from app.core.lifecycle.container import get_container
from app.modules.tasks.domain import (
    AddPayload,
    DispatchError,
    ExamplePayload,
    ProgressPayload,
    ReversePayload,
    TaskConflictError,
    TaskNotFoundError,
    TaskStatus,
)
from app.modules.tasks.rpc import (
    AddCreateParams,
    ProgressCreateParams,
    ReverseCreateParams,
    TaskCreateParams,
    TaskIdParams,
    TaskListParams,
    task_handler,
)
from app.modules.tasks.schemas import TaskPage, TaskResponse
from app.modules.tasks.service import TaskService


def get_task_service(request: Request) -> TaskService:
    """Resolve the application-owned service; transactions remain service-scoped."""
    return get_container(request.app).tasks


def create_router() -> APIRouter:
    """Expose typed submission and durable status endpoints."""
    router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])

    @router.post(
        "/example",
        response_model=TaskResponse,
        status_code=202,
        openapi_extra={"x-websocket-method": "tasks.example"},
    )
    @websocket_handler(TaskCreateParams, task_handler("create"))
    async def submit_example(
        payload: ExamplePayload,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        try:
            return await service.create(payload)
        except DispatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Task dispatch unavailable",
                    "task_id": str(error.task_id),
                },
            ) from error

    @router.post(
        "/add",
        response_model=TaskResponse,
        status_code=202,
        openapi_extra={"x-websocket-method": "tasks.add"},
    )
    @websocket_handler(AddCreateParams, task_handler("create"))
    async def submit_addition(
        payload: AddPayload,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        """Queue addition of two validated numbers."""
        try:
            return await service.create(payload)
        except DispatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Task dispatch unavailable",
                    "task_id": str(error.task_id),
                },
            ) from error

    @router.post(
        "/progress",
        response_model=TaskResponse,
        status_code=202,
        openapi_extra={"x-websocket-method": "tasks.progress"},
    )
    @websocket_handler(ProgressCreateParams, task_handler("create"))
    async def submit_progress(
        payload: ProgressPayload,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        """Queue sum-of-squares batches with optional percentage updates."""
        try:
            return await service.create(payload)
        except DispatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Task dispatch unavailable",
                    "task_id": str(error.task_id),
                },
            ) from error

    @router.post(
        "/reverse",
        response_model=TaskResponse,
        status_code=202,
        openapi_extra={"x-websocket-method": "tasks.reverse"},
    )
    @websocket_handler(ReverseCreateParams, task_handler("create"))
    async def submit_reverse(
        payload: ReversePayload,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        """Queue text reversal for the dedicated routing worker."""
        try:
            return await service.create(payload)
        except DispatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Task dispatch unavailable",
                    "task_id": str(error.task_id),
                },
            ) from error

    @router.get(
        "/{task_id}", response_model=TaskResponse, openapi_extra={"x-websocket-method": "tasks.get"}
    )
    @websocket_handler(TaskIdParams, task_handler("get"))
    async def get_task(
        task_id: UUID,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        record = await service.get(task_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return record

    @router.get("", response_model=TaskPage, openapi_extra={"x-websocket-method": "tasks.list"})
    @websocket_handler(TaskListParams, task_handler("list"))
    async def list_tasks(
        service: Annotated[TaskService, Depends(get_task_service)],
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        status: TaskStatus | None = None,
    ) -> TaskPage:
        return await service.list(limit=limit, offset=offset, status=status)

    @router.post(
        "/{task_id}/cancel",
        response_model=TaskResponse,
        openapi_extra={"x-websocket-method": "tasks.cancel"},
    )
    @websocket_handler(TaskIdParams, task_handler("cancel"))
    async def cancel_task(
        task_id: UUID,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        try:
            return await service.cancel(task_id)
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail="Task not found") from error
        except TaskConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @router.post(
        "/{task_id}/retry",
        response_model=TaskResponse,
        status_code=202,
        openapi_extra={"x-websocket-method": "tasks.retry"},
    )
    @websocket_handler(TaskIdParams, task_handler("retry"))
    async def retry_task(
        task_id: UUID,
        service: Annotated[TaskService, Depends(get_task_service)],
    ) -> TaskResponse:
        try:
            return await service.retry(task_id)
        except TaskNotFoundError as error:
            raise HTTPException(status_code=404, detail="Task not found") from error
        except TaskConflictError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except DispatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Task dispatch unavailable",
                    "task_id": str(error.task_id),
                },
            ) from error

    return router

"""Internal WebSocket adapters calling task services without HTTP dispatch."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from fastapi import WebSocket
from pydantic import BaseModel, ConfigDict, Field

from app.api.websocket.rpc import RpcError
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


class TaskListParams(BaseModel):
    """Bounded history input shared with the WebSocket discovery schema."""

    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    status: TaskStatus | None = None


class TaskIdParams(BaseModel):
    """Validate task identifiers before invoking services."""

    model_config = ConfigDict(extra="forbid")
    task_id: UUID


class TaskCreateParams(BaseModel):
    """Retain the existing named payload protocol."""

    model_config = ConfigDict(extra="forbid")
    payload: ExamplePayload


class AddCreateParams(BaseModel):
    """Named addition input for internal WebSocket callers."""

    model_config = ConfigDict(extra="forbid")
    payload: AddPayload


class ProgressCreateParams(BaseModel):
    """Optional progress reporting for a bounded batch task."""

    model_config = ConfigDict(extra="forbid")
    payload: ProgressPayload


class ReverseCreateParams(BaseModel):
    """Validated input for the routing demonstration."""

    model_config = ConfigDict(extra="forbid")
    payload: ReversePayload


def task_handler(action: str) -> Callable[[WebSocket, Any], Awaitable[Any]]:
    """Bind an explicit operation; untrusted messages cannot select service attributes."""
    if action not in {"list", "get", "create", "cancel", "retry"}:
        raise ValueError("Unknown task handler")

    async def handle(socket: WebSocket, params: Any) -> Any:
        service = get_container(socket.app).tasks
        try:
            if action == "list":
                return await service.list(**params.model_dump())
            if action == "create":
                return await service.create(params.payload)
            if action == "cancel":
                return await service.cancel(params.task_id)
            if action == "retry":
                return await service.retry(params.task_id)
            result = await service.get(params.task_id)
            if result is None:
                raise TaskNotFoundError(params.task_id)
            return result
        except TaskNotFoundError as error:
            raise RpcError(-32000, "Task not found", {"status": 404}) from error
        except TaskConflictError as error:
            raise RpcError(-32000, str(error), {"status": 409}) from error
        except DispatchError as error:
            raise RpcError(
                -32000,
                "Task dispatch unavailable",
                {
                    "status": 503,
                    "task_id": str(error.task_id),
                },
            ) from error

    return handle

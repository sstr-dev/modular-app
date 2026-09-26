"""Internal worker discovery handlers using application-owned resources."""

from fastapi import WebSocket
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from app.api.websocket.rpc import RpcError
from app.core.lifecycle.container import get_container
from app.core.workers.history import WorkerHistoryPage, read_history
from app.core.workers.registry import RegistryUnavailableError
from app.core.workers.schemas import WorkerPage


class WorkerListParams(BaseModel):
    """Bound the number of registrations requested by a socket peer."""

    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=100, ge=1, le=1000)
    active_only: bool = True


class WorkerHistoryParams(BaseModel):
    """Add pagination for persisted snapshots."""

    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


async def list_workers(socket: WebSocket, params: WorkerListParams) -> WorkerPage:
    """Read live registrations directly from the registry service."""
    try:
        return await get_container(socket.app).workers.list(
            params.limit,
            active_only=params.active_only,
        )
    except RegistryUnavailableError as error:
        raise RpcError(-32000, "Worker registry unavailable", {"status": 503}) from error


async def worker_history(socket: WebSocket, params: WorkerHistoryParams) -> WorkerHistoryPage:
    """Read snapshots without treating them as live presence."""
    container = get_container(socket.app)
    if not container.settings.worker_metadata_persist:
        return WorkerHistoryPage(
            enabled=False,
            snapshots=[],
            limit=params.limit,
            offset=params.offset,
        )
    try:
        return await read_history(container.database, params.limit, params.offset)
    except SQLAlchemyError as error:
        raise RpcError(-32000, "Worker history unavailable", {"status": 503}) from error

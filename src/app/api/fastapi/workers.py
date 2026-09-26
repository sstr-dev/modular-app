"""Read-only worker registration and presence endpoint."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy.exc import SQLAlchemyError

from app.api.websocket.rpc import websocket_handler
from app.api.websocket.workers import (
    WorkerHistoryParams,
    WorkerListParams,
)
from app.api.websocket.workers import (
    list_workers as rpc_list_workers,
)
from app.api.websocket.workers import (
    worker_history as rpc_worker_history,
)
from app.core.lifecycle.container import get_container
from app.core.workers.history import WorkerHistoryPage, read_history
from app.core.workers.registry import RegistryUnavailableError
from app.core.workers.schemas import WorkerPage


def create_router() -> APIRouter:
    """Expose presence without querying Celery control from an HTTP request."""
    router = APIRouter(prefix="/api/v1/workers", tags=["workers"])

    @router.get("", response_model=WorkerPage, openapi_extra={"x-websocket-method": "workers.list"})
    @websocket_handler(WorkerListParams, rpc_list_workers)
    async def list_workers(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        active_only: bool = True,
    ) -> WorkerPage:
        try:
            return await get_container(request.app).workers.list(limit, active_only=active_only)
        except RegistryUnavailableError as error:
            raise HTTPException(status_code=503, detail="Worker registry unavailable") from error

    @router.get(
        "/history",
        response_model=WorkerHistoryPage,
        openapi_extra={"x-websocket-method": "workers.history"},
    )
    @websocket_handler(WorkerHistoryParams, rpc_worker_history)
    async def worker_history(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> WorkerHistoryPage:
        """Expose persisted observations separately from live Valkey state."""
        container = get_container(request.app)
        if not container.settings.worker_metadata_persist:
            return WorkerHistoryPage(enabled=False, snapshots=[], limit=limit, offset=offset)
        try:
            return await read_history(container.database, limit, offset)
        except SQLAlchemyError as error:
            raise HTTPException(status_code=503, detail="Worker history unavailable") from error

    return router

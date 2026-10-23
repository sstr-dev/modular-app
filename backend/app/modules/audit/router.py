from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse
from app.modules.audit import service
from app.modules.audit.schemas import LogsPublic
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/logs",
    tags=["logs"],
    dependencies=[Depends(require_permission("audit:read"))],
)


@router.get(
    "/",
    response_model=LogsPublic,
    summary="Read logs",
    description="List audit logs, newest first. Requires audit:read or an active superuser.\n\nFilter by username or message text, exact action or severity, and inclusive\ndate bounds. Returns a paginated list and the total number of matching logs.\nTimestamps are displayed in the application's configured time zone.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_logs(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    search: str = "",
    action: str = "",
    severity: str = "",
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> Any:
    """List audit logs, newest first. Requires audit:read or an active superuser.

    Filter by username or message text, exact action or severity, and inclusive
    date bounds. Returns a paginated list and the total number of matching logs.
    Timestamps are displayed in the application's configured time zone.
    """
    try:
        return await service.handle_read_logs(
            session=session,
            skip=skip,
            limit=limit,
            search=search,
            action=action,
            severity=severity,
            from_date=from_date,
            to_date=to_date,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

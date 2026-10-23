from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.rbac import service
from app.modules.rbac.dependencies import require_permission
from app.modules.rbac.schemas import (
    PermissionCreate,
    PermissionPublic,
    PermissionsPublic,
    PermissionUpdate,
)

router = APIRouter(
    prefix="/permissions",
    tags=["permissions"],
    dependencies=[Depends(require_permission("admin:rbac_manage"))],
)


@router.get(
    "/",
    response_model=PermissionsPublic,
    summary="Read permissions",
    description="List permissions ordered by ID, including the total count before pagination.\n\nRequires admin:rbac_manage or an active superuser.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_permissions(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0, description="Number of records to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=200, description="Maximum number of records to return.")
    ] = 100,
) -> Any:
    """List permissions ordered by ID, including the total count before pagination.

    Requires admin:rbac_manage or an active superuser.
    """
    try:
        return await service.handle_read_permissions(
            session=session, skip=skip, limit=limit
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/",
    response_model=PermissionPublic,
    status_code=201,
    summary="Create permission",
    description="Create a permission. Requires admin:rbac_manage or an active superuser.\n\nDuplicate keys return 409. New records are not system records.\nSupplying is_system or unknown fields returns 422.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def create_permission(session: SessionDep, body: PermissionCreate) -> Any:
    """Create a permission. Requires admin:rbac_manage or an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    try:
        return await service.handle_create_permission(session=session, body=body)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/{permission_id}",
    response_model=PermissionPublic,
    summary="Read permission",
    description="Retrieve a permission by ID. Requires admin:rbac_manage or an active superuser.\n\nReturns 404 if the permission does not exist.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_permission(session: SessionDep, permission_id: int) -> Any:
    """Retrieve a permission by ID. Requires admin:rbac_manage or an active superuser.

    Returns 404 if the permission does not exist.
    """
    try:
        return await service.handle_read_permission(
            session=session, permission_id=permission_id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/{permission_id}",
    response_model=PermissionPublic,
    summary="Update permission",
    description="Partially update a permission. Requires admin:rbac_manage or an active superuser.\n\nOmitted fields remain unchanged. Description and category may be cleared with null.\nKey cannot be null. Supplying is_system or unknown fields returns 422.\nReturns 404 for an unknown ID or 409 for a duplicate key.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_permission(
    session: SessionDep, permission_id: int, body: PermissionUpdate
) -> Any:
    """Partially update a permission. Requires admin:rbac_manage or an active superuser.

    Omitted fields remain unchanged. Description and category may be cleared with null.
    Key cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    try:
        return await service.handle_update_permission(
            session=session, permission_id=permission_id, body=body
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{permission_id}",
    response_model=Message,
    summary="Delete permission",
    description="Delete a permission and its assignments. Requires admin:rbac_manage or an active superuser.\n\nRelated users and roles are preserved. Returns 404 for an unknown ID.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def delete_permission(session: SessionDep, permission_id: int) -> Any:
    """Delete a permission and its assignments. Requires admin:rbac_manage or an active superuser.

    Related users and roles are preserved. Returns 404 for an unknown ID.
    """
    try:
        return await service.handle_delete_permission(
            session=session, permission_id=permission_id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

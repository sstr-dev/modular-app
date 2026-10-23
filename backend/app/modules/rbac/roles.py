from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.rbac import service
from app.modules.rbac.dependencies import require_permission
from app.modules.rbac.schemas import (
    PermissionsPublic,
    RoleCreate,
    RolePermissionsUpdate,
    RolePublic,
    RolesPublic,
    RoleUpdate,
)

router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    dependencies=[Depends(require_permission("admin:rbac_manage"))],
)


@router.get(
    "/{role_id}/permissions",
    response_model=PermissionsPublic,
    summary="Read role permissions",
    description="Read all permissions assigned to a role. Requires admin:rbac_manage or an active superuser.",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Role not found"},
    },
)
async def read_role_permissions(session: SessionDep, role_id: int) -> Any:
    try:
        return await service.handle_read_role_permissions(
            session=session, role_id=role_id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.put(
    "/{role_id}/permissions",
    response_model=PermissionsPublic,
    summary="Replace role permissions",
    description=(
        "Replace all permission assignments for a role, including system roles. "
        "An empty selection clears assignments. Unknown permission IDs are rejected "
        "without changing existing assignments. Requires admin:rbac_manage or an active superuser."
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Role not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
    },
)
async def update_role_permissions(
    session: SessionDep, role_id: int, body: RolePermissionsUpdate
) -> Any:
    try:
        return await service.handle_update_role_permissions(
            session=session, role_id=role_id, permission_ids=body.permission_ids
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/",
    response_model=RolesPublic,
    summary="Read roles",
    description="List roles ordered by ID, including the total count before pagination.\n\nRequires admin:rbac_manage or an active superuser.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_roles(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0, description="Number of records to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=200, description="Maximum number of records to return.")
    ] = 100,
) -> Any:
    """List roles ordered by ID, including the total count before pagination.

    Requires admin:rbac_manage or an active superuser.
    """
    try:
        return await service.handle_read_roles(session=session, skip=skip, limit=limit)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/",
    response_model=RolePublic,
    status_code=201,
    summary="Create role",
    description="Create a role. Requires admin:rbac_manage or an active superuser.\n\nDuplicate keys return 409. New records are not system records.\nSupplying is_system or unknown fields returns 422.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def create_role(session: SessionDep, body: RoleCreate) -> Any:
    """Create a role. Requires admin:rbac_manage or an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    try:
        return await service.handle_create_role(session=session, body=body)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/{role_id}",
    response_model=RolePublic,
    summary="Read role",
    description="Retrieve a role by ID. Requires admin:rbac_manage or an active superuser.\n\nReturns 404 if the role does not exist.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_role(session: SessionDep, role_id: int) -> Any:
    """Retrieve a role by ID. Requires admin:rbac_manage or an active superuser.

    Returns 404 if the role does not exist.
    """
    try:
        return await service.handle_read_role(session=session, role_id=role_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/{role_id}",
    response_model=RolePublic,
    summary="Update role",
    description="Partially update a role. Requires admin:rbac_manage or an active superuser.\n\nOmitted fields remain unchanged. Description may be cleared with null.\nKey and name cannot be null. Supplying is_system or unknown fields returns 422.\nReturns 404 for an unknown ID or 409 for a duplicate key.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_role(session: SessionDep, role_id: int, body: RoleUpdate) -> Any:
    """Partially update a role. Requires admin:rbac_manage or an active superuser.

    Omitted fields remain unchanged. Description may be cleared with null.
    Key and name cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    try:
        return await service.handle_update_role(
            session=session, role_id=role_id, body=body
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{role_id}",
    response_model=Message,
    summary="Delete role",
    description="Delete a role and its assignments. Requires admin:rbac_manage or an active superuser.\n\nRelated users and permissions are preserved. Returns 404 for an unknown ID.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def delete_role(session: SessionDep, role_id: int) -> Any:
    """Delete a role and its assignments. Requires admin:rbac_manage or an active superuser.

    Related users and permissions are preserved. Returns 404 for an unknown ID.
    """
    try:
        return await service.handle_delete_role(session=session, role_id=role_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

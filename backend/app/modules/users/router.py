import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.audit import service as audit_service
from app.modules.auth import service as auth_service
from app.modules.auth.dependencies import (
    CurrentUser,
    SessionDep,
    TokenDep,
    get_client_ip,
    get_current_active_superuser,
)
from app.modules.auth.schemas import UserSessionPublic
from app.modules.rbac.dependencies import require_permission
from app.modules.rbac.schemas import PermissionsPublic
from app.modules.users import service
from app.modules.users.models import User
from app.modules.users.schemas import (
    UpdatePassword,
    UserCreate,
    UserMePublic,
    UserPermissionsUpdate,
    UserPublic,
    UserRegister,
    UserRolesUpdate,
    UsersPublic,
    UserUpdate,
    UserUpdateMe,
    UserWithRolesPublic,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/{user_id}/permissions",
    dependencies=[Depends(require_permission("admin:rbac_manage"))],
    response_model=PermissionsPublic,
    summary="Read direct user permissions",
    description="List direct permissions only, excluding inherited role permissions. Requires admin:rbac_manage or an active superuser.",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "User not found"},
    },
)
async def read_user_permissions(user_id: uuid.UUID, session: SessionDep) -> Any:
    try:
        return await service.handle_read_user_permissions(
            session=session, user_id=user_id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.put(
    "/{user_id}/permissions",
    dependencies=[Depends(require_permission("admin:rbac_manage"))],
    response_model=PermissionsPublic,
    summary="Replace direct user permissions",
    description=(
        "Replace direct permissions only. An empty list removes all direct assignments. "
        "Roles and inherited permissions remain unchanged. Requires admin:rbac_manage or an active superuser."
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "User not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
    },
)
async def update_user_permissions(
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    body: UserPermissionsUpdate,
) -> Any:
    try:
        return await service.handle_update_user_permissions(
            session=session,
            user_id=user_id,
            permission_ids=body.permission_ids,
            current_user=current_user,
            client_ip=get_client_ip(request),
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.put(
    "/{user_id}/roles",
    dependencies=[Depends(require_permission("admin:rbac_manage"))],
    response_model=UserWithRolesPublic,
    summary="Replace user roles",
    description=(
        "Replace the user's role assignments. An empty list removes all roles. "
        "Account attributes, including superuser status, remain unchanged. "
        "Requires admin:rbac_manage or an active superuser."
    ),
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "User not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
    },
)
async def update_user_roles(
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    body: UserRolesUpdate,
) -> Any:
    try:
        return await service.handle_update_user_roles(
            session=session,
            user_id=user_id,
            role_ids=body.role_ids,
            current_user=current_user,
            client_ip=get_client_ip(request),
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UsersPublic,
    summary="Read users",
    description="Retrieve users.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_users(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    """
    Retrieve users.
    """
    try:
        return await service.handle_read_users(session=session, skip=skip, limit=limit)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UserPublic,
    summary="Create user",
    description="Create new user.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def create_user(
    *,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_in: UserCreate,
) -> Any:
    """
    Create new user.
    """
    try:
        return await service.handle_create_user(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            user_in=user_in,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/me",
    response_model=UserPublic,
    summary="Update user me",
    description="Update own user.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_user_me(
    *,
    request: Request,
    session: SessionDep,
    user_in: UserUpdateMe,
    current_user: CurrentUser,
) -> Any:
    """
    Update own user.
    """
    try:
        return await service.handle_update_user_me(
            client_ip=get_client_ip(request),
            session=session,
            user_in=user_in,
            current_user=current_user,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/me/password",
    response_model=Message,
    summary="Update password me",
    description="Update own password.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_password_me(
    *,
    request: Request,
    session: SessionDep,
    body: UpdatePassword,
    current_user: CurrentUser,
) -> Any:
    """
    Update own password.
    """
    try:
        return await service.handle_update_password_me(
            client_ip=get_client_ip(request),
            session=session,
            body=body,
            current_user=current_user,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/me",
    response_model=UserMePublic,
    summary="Read user me",
    description="Get the current user with permission keys from roles and direct assignments. Superuser access is indicated separately by is_superuser.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_user_me(session: SessionDep, current_user: CurrentUser) -> Any:
    """
    Get current user.
    """
    try:
        return await service.handle_read_user_me(
            session=session, current_user=current_user
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/me",
    response_model=Message,
    summary="Delete user me",
    description="Delete own user.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def delete_user_me(session: SessionDep, current_user: CurrentUser) -> Any:
    """
    Delete own user.
    """
    try:
        return await service.handle_delete_user_me(
            session=session, current_user=current_user
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/signup",
    response_model=UserPublic,
    summary="Register user",
    description="Create new user without the need to be logged in.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def register_user(session: SessionDep, user_in: UserRegister) -> Any:
    """
    Create new user without the need to be logged in.
    """
    try:
        return await service.handle_register_user(session=session, user_in=user_in)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/{user_id}",
    response_model=UserPublic,
    summary="Read user by id",
    description="Get a specific user by id.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_user_by_id(
    user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    """
    Get a specific user by id.
    """
    try:
        return await service.handle_read_user_by_id(
            user_id=user_id, session=session, current_user=current_user
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/{user_id}",
    dependencies=[Depends(get_current_active_superuser)],
    response_model=UserPublic,
    summary="Update user",
    description="Update a user.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_user(
    *,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    user_in: UserUpdate,
) -> Any:
    """
    Update a user.
    """
    try:
        return await service.handle_update_user(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            user_id=user_id,
            user_in=user_in,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{user_id}",
    dependencies=[Depends(get_current_active_superuser)],
    summary="Delete user",
    description="Delete a user.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
    response_model=Message,
)
async def delete_user(
    request: Request, session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> Any:
    """
    Delete a user.
    """
    try:
        return await service.handle_delete_user(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            user_id=user_id,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/{user_id}/sessions", response_model=list[UserSessionPublic])
async def read_user_sessions(
    user_id: uuid.UUID,
    session: SessionDep,
    token: TokenDep,
    _admin: Annotated[User, Depends(get_current_active_superuser)],
):
    """List a user's active sessions. Requires an active superuser."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    return await auth_service.list_user_sessions(session, user, token)


@router.delete("/{user_id}/sessions/{session_id}", response_model=Message)
async def revoke_user_session(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    admin: Annotated[User, Depends(get_current_active_superuser)],
):
    """Revoke one session belonging to the selected user. Requires a superuser."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    try:
        await auth_service.revoke_user_session(session, user, session_id)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    await audit_service.write_audit_log(
        session,
        username=admin.email,
        action="user.session_revoked",
        client_ip=get_client_ip(request),
        message=f"User {user_id}, session {session_id}",
    )
    return {"message": "Session revoked"}

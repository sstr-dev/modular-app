from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.api_keys import service
from app.modules.api_keys.schemas import (
    ApiKeyCreate,
    ApiKeyCreateResponse,
    ApiKeyPublic,
    ApiKeysPublic,
    ApiKeyUpdate,
    OwnApiKeyCreate,
)
from app.modules.auth.dependencies import (
    ApiKeyDep,
    CurrentUser,
    SessionDep,
    TokenDep,
    get_client_ip,
)
from app.modules.rbac.dependencies import require_permission


def require_personal_login(
    current_user: CurrentUser, api_key: ApiKeyDep, token: TokenDep
) -> None:
    """Do not let API keys mint new credentials or manage personal keys."""
    if api_key or not token or current_user.is_service_account:
        raise HTTPException(status_code=403, detail="A personal user login is required")


own_router = APIRouter(
    prefix="/users/me/api-keys",
    tags=["api_keys"],
    dependencies=[Depends(require_personal_login)],
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {
            "model": ErrorResponse,
            "description": "Personal login and required permission needed",
        },
        404: {"model": ErrorResponse, "description": "API key not found"},
    },
)


@own_router.get(
    "/",
    response_model=ApiKeysPublic,
    summary="Read own API keys",
    dependencies=[Depends(require_permission("user_api_keys:read_own"))],
    description="Requires user_api_keys:read_own or an active superuser, plus a personal user login.",
)
async def read_own_api_keys(
    session: SessionDep,
    current_user: CurrentUser,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
) -> Any:
    """List only the caller's keys; raw keys and hashes are never returned."""
    try:
        return await service.handle_read_own_api_keys(
            session=session, user_id=current_user.id, skip=skip, limit=limit
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@own_router.post(
    "/",
    response_model=ApiKeyCreateResponse,
    summary="Create own API key",
    dependencies=[Depends(require_permission("user_api_keys:create_own"))],
    description="Requires user_api_keys:create_own or an active superuser, plus a personal user login.",
)
async def create_own_api_key(
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    key_in: OwnApiKeyCreate,
) -> Any:
    """Create a key belonging to the caller. The raw key is shown only once."""
    try:
        return await service.handle_create_api_key(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            key_in=ApiKeyCreate(**key_in.model_dump(), user_id=current_user.id),
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@own_router.delete(
    "/{id}",
    response_model=Message,
    summary="Revoke own API key",
    dependencies=[Depends(require_permission("user_api_keys:delete_own"))],
    description="Requires user_api_keys:delete_own or an active superuser, plus a personal user login.",
)
async def delete_own_api_key(
    request: Request, session: SessionDep, current_user: CurrentUser, id: int
) -> Any:
    """Revoke an owned key; foreign and unknown IDs both return 404."""
    try:
        return await service.handle_delete_own_api_key(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            id=id,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


router = APIRouter(
    dependencies=[Depends(require_permission("api_keys:manage"))],
    prefix="/api-keys",
    tags=["api_keys"],
)


@router.post(
    "/",
    response_model=ApiKeyCreateResponse,
    summary="Create api key",
    description="Requires api_keys:manage or an active superuser. Creating keys for other users or service accounts requires a superuser. The raw key is returned only once.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def create_api_key(
    *,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    key_in: ApiKeyCreate,
) -> Any:
    """
    Mint a new API key. The raw key is returned ONLY in this response.
    """
    try:
        return await service.handle_create_api_key(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            key_in=key_in,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/",
    response_model=ApiKeysPublic,
    summary="Read api keys",
    description="Requires api_keys:manage or an active superuser. Retrieve API keys without hashes.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_api_keys(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
) -> Any:
    """
    Retrieve API keys (hashed_key is never returned).
    """
    try:
        return await service.handle_read_api_keys(
            session=session, skip=skip, limit=limit
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.patch(
    "/{id}",
    response_model=ApiKeyPublic,
    summary="Update api key",
    description="Requires api_keys:manage or an active superuser. Update name, role, expiry, active status or allowed IPs.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_api_key(
    *,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    id: int,
    key_in: ApiKeyUpdate,
) -> Any:
    """
    Update an existing API key (name, role, expiry, active status, allowed IPs).
    """
    try:
        return await service.handle_update_api_key(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            id=id,
            key_in=key_in,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{id}",
    response_model=Message,
    summary="Delete api key",
    description="Requires api_keys:manage or an active superuser. Revoke an API key.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def delete_api_key(
    request: Request, session: SessionDep, current_user: CurrentUser, id: int
) -> Any:
    """
    Revoke an API key.
    """
    try:
        return await service.handle_delete_api_key(
            client_ip=get_client_ip(request),
            session=session,
            current_user=current_user,
            id=id,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

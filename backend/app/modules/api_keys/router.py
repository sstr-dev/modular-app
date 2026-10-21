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
)
from app.modules.auth.dependencies import (
    CurrentUser,
    SessionDep,
    get_client_ip,
    get_current_active_superuser,
)

router = APIRouter(
    dependencies=[Depends(get_current_active_superuser)],
    prefix="/api-keys",
    tags=["api_keys"],
)


@router.post(
    "/",
    response_model=ApiKeyCreateResponse,
    summary="Create api key",
    description="Mint a new API key. The raw key is returned ONLY in this response.",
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
    description="Retrieve API keys (hashed_key is never returned).",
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
    description="Update an existing API key (name, role, expiry, active status, allowed IPs).",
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
    description="Revoke an API key.",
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

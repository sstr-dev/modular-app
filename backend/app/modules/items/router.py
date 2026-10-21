import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query

from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import CurrentUser, SessionDep
from app.modules.items import service
from app.modules.items.schemas import ItemCreate, ItemPublic, ItemsPublic, ItemUpdate

router = APIRouter(prefix="/items", tags=["items"])


@router.get(
    "/",
    response_model=ItemsPublic,
    summary="Read items",
    description="Retrieve items.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_items(
    session: SessionDep,
    current_user: CurrentUser,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Any:
    """
    Retrieve items.
    """
    try:
        return await service.handle_read_items(
            session=session, current_user=current_user, skip=skip, limit=limit
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/{id}",
    response_model=ItemPublic,
    summary="Read item",
    description="Get item by ID.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def read_item(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Any:
    """
    Get item by ID.
    """
    try:
        return await service.handle_read_item(
            session=session, current_user=current_user, id=id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post(
    "/",
    response_model=ItemPublic,
    summary="Create item",
    description="Create new item.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def create_item(
    *, session: SessionDep, current_user: CurrentUser, item_in: ItemCreate
) -> Any:
    """
    Create new item.
    """
    try:
        return await service.handle_create_item(
            session=session, current_user=current_user, item_in=item_in
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.put(
    "/{id}",
    response_model=ItemPublic,
    summary="Update item",
    description="Update an item.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
)
async def update_item(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    id: uuid.UUID,
    item_in: ItemUpdate,
) -> Any:
    """
    Update an item.
    """
    try:
        return await service.handle_update_item(
            session=session, current_user=current_user, id=id, item_in=item_in
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{id}",
    summary="Delete item",
    description="Delete an item.",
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
async def delete_item(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> Any:
    """
    Delete an item.
    """
    try:
        return await service.handle_delete_item(
            session=session, current_user=current_user, id=id
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

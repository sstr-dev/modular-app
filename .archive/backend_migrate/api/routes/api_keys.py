from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_client_ip,
    get_current_active_superuser,
)
from app.crud.api_keys import (
    create_api_key as create_api_key_db,
)
from app.crud.api_keys import (
    get_api_key_by_id,
    get_api_keys,
    get_api_keys_count,
)
from app.crud.api_keys import (
    revoke_api_key as revoke_api_key_db,
)
from app.crud.api_keys import (
    update_api_key as update_api_key_db,
)
from app.crud.audit import write_audit_log
from app.models import (
    ApiKeyCreate,
    ApiKeyCreateResponse,
    ApiKeyPublic,
    ApiKeysPublic,
    ApiKeyUpdate,
    Message,
    User,
)

router = APIRouter(
    dependencies=[Depends(get_current_active_superuser)],
    prefix="/api-keys",
    tags=["api_keys"],
)


@router.post("/", response_model=ApiKeyCreateResponse)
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
    if key_in.user_id is not None and await session.get(User, key_in.user_id) is None:
        raise HTTPException(status_code=404, detail="User not found")
    api_key, raw_key = await create_api_key_db(
        session=session,
        key_in=key_in,
    )
    response = ApiKeyCreateResponse(**api_key.model_dump(), key=raw_key)
    await write_audit_log(
        session,
        username=current_user.email,
        action="create_api_key",
        client_ip=get_client_ip(request),
        message=f"Created API key '{api_key.name}' for user_id={api_key.user_id}",
    )
    return response


@router.get("/", response_model=ApiKeysPublic)
async def read_api_keys(session: SessionDep, skip: int = 0, limit: int = 200) -> Any:
    """
    Retrieve API keys (hashed_key is never returned).
    """
    return ApiKeysPublic(
        data=await get_api_keys(session, skip, limit),
        count=await get_api_keys_count(session),
    )


@router.patch("/{id}", response_model=ApiKeyPublic)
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
    api_key = await get_api_key_by_id(session, id)
    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")
    updated = await update_api_key_db(
        session=session, api_key_db=api_key, key_in=key_in
    )
    await write_audit_log(
        session,
        username=current_user.email,
        action="update_api_key",
        client_ip=get_client_ip(request),
        message=f"Updated API key id={id}",
    )
    return updated


@router.delete("/{id}", response_model=Message)
async def delete_api_key(
    request: Request, session: SessionDep, current_user: CurrentUser, id: int
) -> Message:
    """
    Revoke an API key.
    """
    api_key = await get_api_key_by_id(session, id)
    if not api_key:
        raise HTTPException(status_code=404, detail="API key not found")
    removed_user = await revoke_api_key_db(session, api_key)
    message = f"Revoked API key id={id}"
    if removed_user:
        message += f"; cleaned up orphaned service account user_id={removed_user.id}"
    await write_audit_log(
        session,
        username=current_user.email,
        action="revoke_api_key",
        client_ip=get_client_ip(request),
        message=message,
        severity="WARNING",
    )
    return Message(message="API key revoked")

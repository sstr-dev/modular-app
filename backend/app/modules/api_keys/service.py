import ipaddress
import secrets
import uuid
from asyncio import to_thread as run_in_threadpool
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.security import password_hash
from app.modules.api_keys.exceptions import DomainError
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.schemas import ApiKeyCreate, ApiKeyUpdate
from app.modules.audit import service as audit_service
from app.modules.items import models as items_models
from app.modules.users import models as users_models
from app.modules.users import service as users_service

_PREFIX_LEN = 12


def generate_raw_key() -> str:
    return f"ak_{secrets.token_urlsafe(32)}"


async def create_api_key(
    *, session: AsyncSession, key_in: ApiKeyCreate
) -> tuple[ApiKey, str]:
    user_id = key_in.user_id
    if user_id is None:
        user_id = (await users_service.create_service_account(session)).id
    raw_key = generate_raw_key()
    api_key = ApiKey(
        name=key_in.name,
        expires_at=key_in.expires_at,
        role=key_in.role,
        allowed_ips=key_in.allowed_ips,
        prefix=raw_key[:_PREFIX_LEN],
        hashed_key=await run_in_threadpool(password_hash.hash, raw_key),
        user_id=user_id,
    )
    session.add(api_key)
    await commit(session)
    await session.refresh(api_key)
    await domain_events.publish(
        session,
        "api_keys.created",
        domain_events.ApiKeyCreated(api_key_id=api_key.id, user_id=api_key.user_id),
    )
    return (api_key, raw_key)


async def update_api_key(
    *, session: AsyncSession, api_key_db: ApiKey, key_in: ApiKeyUpdate
) -> ApiKey:
    update_dict = key_in.model_dump(exclude_unset=True)
    api_key_db.sqlmodel_update(update_dict)
    session.add(api_key_db)
    await commit(session)
    await session.refresh(api_key_db)
    return api_key_db


def ip_allowed(allowed_ips: str, client_ip: str) -> bool:
    if allowed_ips.strip() == "0.0.0.0/0":
        return True
    if not client_ip:
        return False
    try:
        client = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in allowed_ips.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if client in network:
            return True
    return False


async def get_api_keys(
    session: AsyncSession, skip: int = 0, limit: int = 200
) -> list[ApiKey]:
    return list((await session.exec(select(ApiKey).offset(skip).limit(limit))).all())


async def get_api_keys_count(session: AsyncSession) -> int:
    return (await session.exec(select(func.count()).select_from(ApiKey))).one()


async def get_api_key_by_id(session: AsyncSession, id: int) -> ApiKey | None:
    return await session.get(ApiKey, id)


async def authenticate_api_key(session: AsyncSession, raw_key: str) -> ApiKey | None:
    prefix = raw_key[:_PREFIX_LEN]
    candidates = (
        await session.exec(
            select(ApiKey).where(ApiKey.prefix == prefix, ApiKey.is_active.is_(True))
        )
    ).all()
    for candidate in candidates:
        if not await run_in_threadpool(
            password_hash.verify, raw_key, candidate.hashed_key
        ):
            continue
        if candidate.expires_at:
            expires_at = candidate.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at <= datetime.now(UTC):
                return None
        return candidate
    return None


async def touch_last_used(session: AsyncSession, api_key: ApiKey) -> None:
    api_key.last_used_at = datetime.now(UTC)
    session.add(api_key)
    await commit(session)


async def revoke_api_key(
    session: AsyncSession, api_key: ApiKey
) -> users_models.User | None:
    """Delete the key; clean up its backing service account if orphaned.

    The service account is hard-deleted unless some other row (e.g. an Item
    it created) still references it, in which case it's deactivated instead
    so it can never authenticate again without leaving a dangling FK.
    """
    user_id = api_key.user_id
    await session.delete(api_key)
    await commit(session)
    user = await session.get(users_models.User, user_id)
    if user and user.is_service_account:
        remaining = (
            await session.exec(select(ApiKey).where(ApiKey.user_id == user_id))
        ).first()
        if remaining is None:
            has_items = (
                await session.exec(
                    select(items_models.Item.id)
                    .where(items_models.Item.owner_id == user_id)
                    .limit(1)
                )
            ).first()
            if has_items is not None:
                user.is_active = False
                session.add(user)
                await commit(session)
                return user
            try:
                await session.delete(user)
                await session.commit()
                return user
            except IntegrityError:
                await session.rollback()
                user = await session.get(users_models.User, user_id)
                if user:
                    user.is_active = False
                    session.add(user)
                    await session.commit()
                return user
    return None


async def handle_create_api_key(
    *,
    client_ip: str,
    session: AsyncSession,
    current_user: users_models.User,
    key_in: ApiKeyCreate,
) -> Any:
    """
    Mint a new API key. The raw key is returned ONLY in this response.
    """
    if not current_user.is_superuser and key_in.user_id != current_user.id:
        raise DomainError(
            status_code=403,
            detail="Only superusers may create keys for other users or service accounts",
        )
    if (
        key_in.user_id is not None
        and await session.get(users_models.User, key_in.user_id) is None
    ):
        raise DomainError(status_code=404, detail="User not found")
    api_key, raw_key = await create_api_key(session=session, key_in=key_in)
    response = {**api_key.model_dump(), "key": raw_key}
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="create_api_key",
        client_ip=client_ip,
        message=f"Created API key '{api_key.name}' for user_id={api_key.user_id}",
    )
    return response


async def handle_read_api_keys(*, session: AsyncSession, skip: int, limit: int) -> Any:
    """
    Retrieve API keys (hashed_key is never returned).
    """
    return {
        "data": await get_api_keys(session, skip, limit),
        "count": await get_api_keys_count(session),
    }


async def handle_read_own_api_keys(
    *, session: AsyncSession, user_id: uuid.UUID, skip: int, limit: int
) -> dict[str, Any]:
    """Filter both the rows and the count by the authenticated owner."""
    records = (
        await session.exec(
            select(ApiKey)
            .where(ApiKey.user_id == user_id)
            .order_by(ApiKey.id)
            .offset(skip)
            .limit(limit)
        )
    ).all()
    count = (
        await session.exec(
            select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user_id)
        )
    ).one()
    return {"data": list(records), "count": count}


async def handle_delete_own_api_key(
    *, client_ip: str, session: AsyncSession, current_user: users_models.User, id: int
) -> dict[str, Any]:
    """Revoke only an owned key without deleting or deactivating its owner."""
    api_key = (
        await session.exec(
            select(ApiKey).where(ApiKey.id == id, ApiKey.user_id == current_user.id)
        )
    ).first()
    if api_key is None:
        raise DomainError(status_code=404, detail="API key not found")
    await session.delete(api_key)
    await commit(session)
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="revoke_api_key",
        client_ip=client_ip,
        message=f"Revoked own API key id={id}",
        severity="WARNING",
    )
    return {"message": "API key revoked"}


async def handle_update_api_key(
    *,
    client_ip: str,
    session: AsyncSession,
    current_user: users_models.User,
    id: int,
    key_in: ApiKeyUpdate,
) -> Any:
    """
    Update an existing API key (name, role, expiry, active status, allowed IPs).
    """
    api_key = await get_api_key_by_id(session, id)
    if not api_key:
        raise DomainError(status_code=404, detail="API key not found")
    updated = await update_api_key(session=session, api_key_db=api_key, key_in=key_in)
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="update_api_key",
        client_ip=client_ip,
        message=f"Updated API key id={id}",
    )
    return updated


async def handle_delete_api_key(
    *, client_ip: str, session: AsyncSession, current_user: users_models.User, id: int
) -> dict[str, Any]:
    """
    Revoke an API key.
    """
    api_key = await get_api_key_by_id(session, id)
    if not api_key:
        raise DomainError(status_code=404, detail="API key not found")
    removed_user = await revoke_api_key(session, api_key)
    message = f"Revoked API key id={id}"
    if removed_user:
        message += f"; cleaned up orphaned service account user_id={removed_user.id}"
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="revoke_api_key",
        client_ip=client_ip,
        message=message,
        severity="WARNING",
    )
    return {"message": "API key revoked"}

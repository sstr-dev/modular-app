import ipaddress
import secrets
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.security import password_hash
from app.models import ApiKey, ApiKeyCreate, ApiKeyUpdate, Item, User

_PREFIX_LEN = 12


def generate_raw_key() -> str:
    return f"ncmcp_{secrets.token_urlsafe(32)}"


async def _create_service_account(session: AsyncSession) -> User:
    service_user = User(
        email=f"apikey-{secrets.token_hex(4)}@service.example.com",
        is_superuser=True,
        is_active=True,
        password_login_enabled=False,
        hashed_password=await run_in_threadpool(
            password_hash.hash, secrets.token_urlsafe(32)
        ),
        is_service_account=True,
    )
    session.add(service_user)
    await session.flush()
    return service_user


async def create_api_key(
    *, session: AsyncSession, key_in: ApiKeyCreate
) -> tuple[ApiKey, str]:
    user_id = key_in.user_id
    if user_id is None:
        user_id = (await _create_service_account(session)).id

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
    await session.commit()
    await session.refresh(api_key)
    return api_key, raw_key


async def update_api_key(
    *, session: AsyncSession, api_key_db: ApiKey, key_in: ApiKeyUpdate
) -> ApiKey:
    update_dict = key_in.model_dump(exclude_unset=True)
    api_key_db.sqlmodel_update(update_dict)
    session.add(api_key_db)
    await session.commit()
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
            select(ApiKey).where(ApiKey.prefix == prefix, ApiKey.is_active == True)  # noqa: E712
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
    await session.commit()


async def revoke_api_key(session: AsyncSession, api_key: ApiKey) -> User | None:
    """Delete the key; clean up its backing service account if orphaned.

    The service account is hard-deleted unless some other row (e.g. an Item
    it created) still references it, in which case it's deactivated instead
    so it can never authenticate again without leaving a dangling FK.
    """
    user_id = api_key.user_id
    await session.delete(api_key)
    await session.commit()

    user = await session.get(User, user_id)
    if user and user.is_service_account:
        remaining = (
            await session.exec(select(ApiKey).where(ApiKey.user_id == user_id))
        ).first()
        if remaining is None:
            has_items = (
                await session.exec(
                    select(Item.id).where(Item.owner_id == user_id).limit(1)
                )
            ).first()
            if has_items is not None:
                user.is_active = False
                session.add(user)
                await session.commit()
                return user
            try:
                await session.delete(user)
                await session.commit()
                return user
            except IntegrityError:
                await session.rollback()
                user = await session.get(User, user_id)
                if user:
                    user.is_active = False
                    session.add(user)
                    await session.commit()
                return user
    return None

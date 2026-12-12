import secrets
import uuid
from asyncio import to_thread as run_in_threadpool
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import selectinload
from sqlmodel import col, func, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.models import relation
from app.core.security import (
    get_password_hash_async,
    password_hash,
    verify_password_async,
)
from app.modules.audit import service as audit_service
from app.modules.auth.models import OIDCRoleGrant, OIDCSettings, UserSession
from app.modules.notifications import service as notifications_service
from app.modules.notifications.settings import mail_config
from app.modules.rbac import models as rbac_models
from app.modules.rbac import service as rbac_service
from app.modules.users.config import get_settings
from app.modules.users.exceptions import DomainError
from app.modules.users.models import User
from app.modules.users.schemas import (
    Appearance,
    OIDCRolePublic,
    UpdatePassword,
    UserCreate,
    UserRegister,
    UserUpdate,
    UserUpdateMe,
    UserWithRolesPublic,
)


async def create_user(
    *, session: AsyncSession, user_create: UserCreate | UserRegister
) -> User:
    role_ids = (
        set(user_create.role_ids) if isinstance(user_create, UserCreate) else set()
    )
    roles = (
        list(
            (
                await session.exec(
                    select(rbac_models.Role).where(
                        col(rbac_models.Role.id).in_(role_ids)
                    )
                )
            ).all()
        )
        if role_ids
        else []
    )
    if len(roles) != len(role_ids):
        raise DomainError(status_code=422, detail="Unknown role IDs")
    db_obj = User.model_validate(
        user_create,
        update={"hashed_password": await get_password_hash_async(user_create.password)},
    )
    db_obj.roles = roles
    session.add(db_obj)
    await commit(session)
    await session.refresh(db_obj)
    return db_obj


async def update_user(
    *, session: AsyncSession, db_user: User, user_in: UserUpdate
) -> Any:
    user_data = user_in.model_dump(exclude_unset=True)
    extra_data = {}
    if "password" in user_data:
        password = user_data["password"]
        hashed_password = await get_password_hash_async(password)
        extra_data["hashed_password"] = hashed_password
        await session.exec(
            update(UserSession)
            .where(col(UserSession.user_id) == db_user.id)
            .values(revoked_at=datetime.now(UTC))
        )
    changed_fields = tuple(
        sorted(
            key
            for key, value in user_data.items()
            if key == "password" or getattr(db_user, key, None) != value
        )
    )
    db_user.sqlmodel_update(user_data, update=extra_data)
    session.add(db_user)
    await commit(session)
    await session.refresh(db_user)
    if changed_fields:
        await domain_events.publish(
            session,
            "users.updated",
            domain_events.UserUpdated(
                user_id=db_user.id, changed_fields=changed_fields
            ),
        )
    return db_user


async def get_user_by_email(*, session: AsyncSession, email: str) -> User | None:
    statement = select(User).where(User.email == email)
    session_user = (await session.exec(statement)).first()
    return session_user


async def handle_read_users(*, session: AsyncSession, skip: int, limit: int) -> Any:
    """
    Retrieve users.
    """
    count_statement = select(func.count()).select_from(User)
    count = (await session.exec(count_statement)).one()
    statement = (
        select(User)
        .options(selectinload(relation(User.roles)))
        .order_by(col(User.created_at).desc())
        .offset(skip)
        .limit(limit)
    )
    users = (await session.exec(statement)).all()
    users_public = [UserWithRolesPublic.model_validate(user) for user in users]
    by_id = {user.id: user for user in users_public}
    if by_id:
        grants = await session.exec(
            select(OIDCRoleGrant.user_id, rbac_models.Role, OIDCSettings)
            .join(
                rbac_models.Role, col(rbac_models.Role.id) == col(OIDCRoleGrant.role_id)
            )
            .join(OIDCSettings, col(OIDCSettings.id) == col(OIDCRoleGrant.provider_id))
            .where(col(OIDCRoleGrant.user_id).in_(by_id))
            .order_by(col(OIDCSettings.slug), col(rbac_models.Role.name))
        )
        for user_id, role, provider in grants:
            by_id[user_id].oidc_roles.append(
                OIDCRolePublic(
                    **role.model_dump(),
                    provider_id=provider.id,
                    provider_slug=provider.slug,
                    provider_enabled=provider.enabled,
                )
            )
    return {"data": users_public, "count": count}


async def handle_update_user_roles(
    *,
    session: AsyncSession,
    user_id: uuid.UUID,
    role_ids: list[int],
    current_user: User,
    client_ip: str,
) -> User:
    """Validate all roles before replacing assignments in one transaction."""
    user = (
        await session.exec(
            select(User)
            .where(User.id == user_id)
            .options(selectinload(relation(User.roles)))
            .with_for_update()
        )
    ).first()
    if user is None:
        raise DomainError(status_code=404, detail="User not found")
    selected_ids = set(role_ids)
    roles = (
        list(
            (
                await session.exec(
                    select(rbac_models.Role)
                    .where(col(rbac_models.Role.id).in_(selected_ids))
                    .order_by(col(rbac_models.Role.id))
                )
            ).all()
        )
        if selected_ids
        else []
    )
    if len(roles) != len(selected_ids):
        raise DomainError(status_code=422, detail="Unknown role IDs")
    user.roles = roles
    session.add(user)
    await commit(session)
    await domain_events.publish(
        session,
        "users.updated",
        domain_events.UserUpdated(user_id=user.id, changed_fields=("roles",)),
    )
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="update_user_roles",
        client_ip=client_ip,
        message=f"Updated roles for user_id={user_id}: role_ids={sorted(selected_ids)}",
    )
    return user


async def handle_read_user_permissions(
    *, session: AsyncSession, user_id: uuid.UUID
) -> dict[str, Any]:
    """Return direct assignments only; inherited role permissions are excluded."""
    if await session.get(User, user_id) is None:
        raise DomainError(status_code=404, detail="User not found")
    permissions = (
        await session.exec(
            select(rbac_models.Permission)
            .join(
                rbac_models.UserPermission,
                col(rbac_models.UserPermission.permission_id)
                == col(rbac_models.Permission.id),
            )
            .where(col(rbac_models.UserPermission.user_id) == user_id)
            .order_by(col(rbac_models.Permission.id))
        )
    ).all()
    return {"data": list(permissions), "count": len(permissions)}


async def handle_update_user_permissions(
    *,
    session: AsyncSession,
    user_id: uuid.UUID,
    permission_ids: list[int],
    current_user: User,
    client_ip: str,
) -> dict[str, Any]:
    """Validate and replace direct assignments atomically, preserving roles."""
    user = (
        await session.exec(
            select(User)
            .where(User.id == user_id)
            .options(selectinload(relation(User.direct_permissions)))
            .with_for_update()
        )
    ).first()
    if user is None:
        raise DomainError(status_code=404, detail="User not found")
    selected_ids = set(permission_ids)
    permissions = (
        list(
            (
                await session.exec(
                    select(rbac_models.Permission)
                    .where(col(rbac_models.Permission.id).in_(selected_ids))
                    .order_by(col(rbac_models.Permission.id))
                )
            ).all()
        )
        if selected_ids
        else []
    )
    if len(permissions) != len(selected_ids):
        raise DomainError(status_code=422, detail="Unknown permission IDs")
    user.direct_permissions = permissions
    session.add(user)
    await commit(session)
    await domain_events.publish(
        session,
        "users.updated",
        domain_events.UserUpdated(
            user_id=user.id, changed_fields=("direct_permissions",)
        ),
    )
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="update_user_permissions",
        client_ip=client_ip,
        message=f"Updated direct permissions for user_id={user_id}: permission_ids={sorted(selected_ids)}",
    )
    return {"data": permissions, "count": len(permissions)}


async def handle_create_user(
    *, client_ip: str, session: AsyncSession, current_user: User, user_in: UserCreate
) -> Any:
    """
    Create new user.
    """
    user = await get_user_by_email(session=session, email=user_in.email)
    if user:
        raise DomainError(
            status_code=400,
            detail="The user with this email already exists in the system.",
        )
    user = await create_user(session=session, user_create=user_in)
    config = await mail_config(session)
    if config.enabled and user_in.email:
        email_data = await run_in_threadpool(
            notifications_service.generate_new_account_email,
            email_to=user_in.email,
            username=user_in.email,
            password=user_in.password,
        )
        await run_in_threadpool(
            notifications_service.send_email,
            email_to=user_in.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
            config=config,
        )
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="create_user",
        client_ip=client_ip,
        message=f"Created user {user_in.email}",
    )
    return user


async def handle_update_user_me(
    *, client_ip: str, session: AsyncSession, user_in: UserUpdateMe, current_user: User
) -> Any:
    """
    Update own user.
    """
    if user_in.email:
        existing_user = await get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != current_user.id:
            raise DomainError(
                status_code=409, detail="User with this email already exists"
            )
    user_data = user_in.model_dump(exclude_unset=True)
    changed_fields = tuple(
        sorted(
            key
            for key, value in user_data.items()
            if getattr(current_user, key, None) != value
        )
    )
    current_user.sqlmodel_update(user_data)
    session.add(current_user)
    await commit(session)
    await session.refresh(current_user)
    if changed_fields:
        await domain_events.publish(
            session,
            "users.updated",
            domain_events.UserUpdated(
                user_id=current_user.id, changed_fields=changed_fields
            ),
        )
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="update_user_me",
        client_ip=client_ip,
        message="Updated own profile",
    )
    return current_user


async def handle_update_password_me(
    *, client_ip: str, session: AsyncSession, body: UpdatePassword, current_user: User
) -> Any:
    """
    Update own password.
    """
    if not current_user.password_login_enabled or not current_user.hashed_password:
        raise DomainError(status_code=400, detail="Password login is not enabled")
    verified, _ = await verify_password_async(
        body.current_password, current_user.hashed_password
    )
    if not verified:
        raise DomainError(status_code=400, detail="Incorrect password")
    if body.current_password == body.new_password:
        raise DomainError(
            status_code=400, detail="New password cannot be the same as the current one"
        )
    hashed_password = await get_password_hash_async(body.new_password)
    current_user.hashed_password = hashed_password
    await session.exec(
        update(UserSession)
        .where(col(UserSession.user_id) == current_user.id)
        .values(revoked_at=datetime.now(UTC))
    )
    session.add(current_user)
    await commit(session)
    await domain_events.publish(
        session,
        "users.updated",
        domain_events.UserUpdated(
            user_id=current_user.id, changed_fields=("password",)
        ),
    )
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="change_password",
        client_ip=client_ip,
        message="Changed own password",
    )
    return {"message": "Password updated successfully"}


async def update_appearance(
    *, session: AsyncSession, user: User, appearance: Appearance
) -> Appearance:
    """Store the UI appearance of a user (cosmetic, therefore not audited)."""
    user.appearance = appearance.model_dump()
    session.add(user)
    await commit(session)
    return appearance


async def handle_read_user_me(*, session: AsyncSession, current_user: User) -> Any:
    """Get the current user and the union of assigned permission keys."""
    permissions = await rbac_service.get_user_permission_keys(
        session=session, user_id=current_user.id
    )
    return {
        **current_user.model_dump(exclude={"hashed_password"}),
        "permissions": sorted(permissions),
    }


async def handle_delete_user_me(*, session: AsyncSession, current_user: User) -> Any:
    """
    Delete own user.
    """
    if current_user.is_superuser:
        raise DomainError(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    await session.delete(current_user)
    await commit(session)
    return {"message": "User deleted successfully"}


async def handle_register_user(*, session: AsyncSession, user_in: UserRegister) -> Any:
    """
    Create new user without the need to be logged in.
    """
    from app.modules.app_settings.service import read_settings, registration_allowed

    if not registration_allowed(await read_settings(session)):
        raise DomainError(status_code=403, detail="Registration is disabled")
    user = await get_user_by_email(session=session, email=user_in.email)
    if user:
        raise DomainError(
            status_code=400,
            detail="The user with this email already exists in the system",
        )
    user_create = user_in
    user = await create_user(session=session, user_create=user_create)
    return user


async def handle_read_user_by_id(
    *, user_id: uuid.UUID, session: AsyncSession, current_user: User
) -> Any:
    """
    Get a specific user by id.
    """
    user = await session.get(User, user_id)
    if user == current_user:
        return user
    if not current_user.is_superuser:
        raise DomainError(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    if user is None:
        raise DomainError(status_code=404, detail="User not found")
    return user


async def handle_update_user(
    *,
    client_ip: str,
    session: AsyncSession,
    current_user: User,
    user_id: uuid.UUID,
    user_in: UserUpdate,
) -> Any:
    """
    Update a user.
    """
    db_user = await session.get(User, user_id)
    if not db_user:
        raise DomainError(
            status_code=404, detail="The user with this id does not exist in the system"
        )
    if user_in.email:
        existing_user = await get_user_by_email(session=session, email=user_in.email)
        if existing_user and existing_user.id != user_id:
            raise DomainError(
                status_code=409, detail="User with this email already exists"
            )
    db_user = await update_user(session=session, db_user=db_user, user_in=user_in)
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="update_user",
        client_ip=client_ip,
        message=f"Updated user {db_user.email}",
    )
    return db_user


async def handle_delete_user(
    *, client_ip: str, session: AsyncSession, current_user: User, user_id: uuid.UUID
) -> dict[str, Any]:
    """
    Delete a user.
    """
    user = await session.get(User, user_id)
    if not user:
        raise DomainError(status_code=404, detail="User not found")
    if user == current_user:
        raise DomainError(
            status_code=403, detail="Super users are not allowed to delete themselves"
        )
    email = user.email
    await session.delete(user)
    await commit(session)
    await audit_service.write_audit_log(
        session,
        username=current_user.email,
        action="delete_user",
        client_ip=client_ip,
        message=f"Deleted user {email}",
        severity="WARNING",
    )
    return {"message": "User deleted successfully"}


async def create_service_account(session: AsyncSession) -> User:
    service_user = User(
        email=f"apikey-{secrets.token_hex(4)}@{get_settings().SERVICE_ACCOUNT_DOMAIN}",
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

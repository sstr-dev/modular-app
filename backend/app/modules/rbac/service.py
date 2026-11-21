import uuid
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.modules.auth.models import OIDCRoleGrant, OIDCSettings
from app.modules.rbac.exceptions import DomainError
from app.modules.rbac.models import (
    Permission,
    Role,
    RolePermission,
    UserPermission,
    UserRole,
)
from app.modules.rbac.schemas import (
    PermissionCreate,
    PermissionUpdate,
    RoleCreate,
    RoleUpdate,
)


async def get_user_permission_keys(
    *, session: AsyncSession, user_id: uuid.UUID
) -> frozenset[str]:
    """Read the union of role permissions and direct user permissions."""
    direct = (
        select(Permission.key)
        .join(UserPermission, col(UserPermission.permission_id) == col(Permission.id))
        .where(UserPermission.user_id == user_id)
    )
    inherited = (
        select(Permission.key)
        .join(RolePermission, col(RolePermission.permission_id) == col(Permission.id))
        .join(UserRole, col(UserRole.role_id) == col(RolePermission.role_id))
        .where(UserRole.user_id == user_id)
    )
    oidc = (
        select(Permission.key)
        .join(RolePermission, col(RolePermission.permission_id) == col(Permission.id))
        .join(OIDCRoleGrant, col(OIDCRoleGrant.role_id) == col(RolePermission.role_id))
        .join(OIDCSettings, col(OIDCSettings.id) == col(OIDCRoleGrant.provider_id))
        .where(
            col(OIDCRoleGrant.user_id) == user_id, col(OIDCSettings.enabled).is_(True)
        )
    )
    keys = direct.union(inherited, oidc).subquery()
    result = await session.exec(select(keys.c.key))
    return frozenset(result.all())


async def handle_read_roles(
    *, session: AsyncSession, skip: int, limit: int
) -> dict[str, Any]:
    """List roles ordered by ID, including the total count before pagination.

    Requires admin:rbac_manage or an active superuser.
    """
    count = (await session.exec(select(func.count()).select_from(Role))).one()
    records = (
        await session.exec(
            select(Role).order_by(col(Role.id)).offset(skip).limit(limit)
        )
    ).all()
    return {"data": list(records), "count": count}


async def handle_create_role(*, session: AsyncSession, body: RoleCreate) -> Role:
    """Create a role. Requires admin:rbac_manage or an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    record = Role.model_validate(body)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise DomainError(status_code=409, detail="Role key already exists")
    await session.refresh(record)
    return record


async def handle_read_role(*, session: AsyncSession, role_id: int) -> Role:
    """Retrieve a role by ID. Requires admin:rbac_manage or an active superuser.

    Returns 404 if the role does not exist.
    """
    record = await session.get(Role, role_id)
    if record is None:
        raise DomainError(status_code=404, detail="Role not found")
    return record


async def handle_read_role_permissions(
    *, session: AsyncSession, role_id: int
) -> dict[str, Any]:
    """Read all permissions assigned to an existing role."""
    await handle_read_role(session=session, role_id=role_id)
    records = (
        await session.exec(
            select(Permission)
            .join(
                RolePermission, col(RolePermission.permission_id) == col(Permission.id)
            )
            .where(RolePermission.role_id == role_id)
            .order_by(col(Permission.id))
        )
    ).all()
    return {"data": list(records), "count": len(records)}


async def handle_update_role_permissions(
    *, session: AsyncSession, role_id: int, permission_ids: list[int]
) -> dict[str, Any]:
    """Validate the complete selection before atomically replacing assignments."""
    role = (
        await session.exec(select(Role).where(Role.id == role_id).with_for_update())
    ).first()
    if role is None:
        raise DomainError(status_code=404, detail="Role not found")
    selected_ids = set(permission_ids)
    records = (
        list(
            (
                await session.exec(
                    select(Permission)
                    .where(col(Permission.id).in_(selected_ids))
                    .order_by(col(Permission.id))
                )
            ).all()
        )
        if selected_ids
        else []
    )
    if len(records) != len(selected_ids):
        raise DomainError(status_code=422, detail="Unknown permission IDs")
    await session.exec(
        delete(RolePermission).where(col(RolePermission.role_id) == role_id)
    )
    session.add_all(
        [
            RolePermission(role_id=role_id, permission_id=id)
            for id in sorted(selected_ids)
        ]
    )
    await commit(session)
    return {"data": records, "count": len(records)}


async def handle_update_role(
    *, session: AsyncSession, role_id: int, body: RoleUpdate
) -> Role:
    """Partially update a role. Requires admin:rbac_manage or an active superuser.

    Omitted fields remain unchanged. Description may be cleared with null.
    Key and name cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    record = await handle_read_role(session=session, role_id=role_id)
    changes = body.model_dump(exclude_unset=True)
    if any(changes[field] is None for field in ("key", "name") if field in changes):
        raise DomainError(status_code=422, detail="Required fields cannot be null")
    record.sqlmodel_update(changes)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise DomainError(status_code=409, detail="Role key already exists")
    await session.refresh(record)
    return record


async def handle_delete_role(*, session: AsyncSession, role_id: int) -> dict[str, Any]:
    """Delete a role and its assignments. Requires admin:rbac_manage or an active superuser.

    Related users and permissions are preserved. Returns 404 for an unknown ID.
    """
    record = await handle_read_role(session=session, role_id=role_id)
    await session.delete(record)
    await session.commit()
    return {"message": "Role deleted"}


async def handle_read_permissions(
    *, session: AsyncSession, skip: int, limit: int
) -> dict[str, Any]:
    """List permissions ordered by ID, including the total count before pagination.

    Requires admin:rbac_manage or an active superuser.
    """
    count = (await session.exec(select(func.count()).select_from(Permission))).one()
    records = (
        await session.exec(
            select(Permission).order_by(col(Permission.id)).offset(skip).limit(limit)
        )
    ).all()
    return {"data": list(records), "count": count}


async def handle_create_permission(
    *, session: AsyncSession, body: PermissionCreate
) -> Permission:
    """Create a permission. Requires admin:rbac_manage or an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    record = Permission.model_validate(body)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise DomainError(status_code=409, detail="Permission key already exists")
    await session.refresh(record)
    return record


async def handle_read_permission(
    *, session: AsyncSession, permission_id: int
) -> Permission:
    """Retrieve a permission by ID. Requires admin:rbac_manage or an active superuser.

    Returns 404 if the permission does not exist.
    """
    record = await session.get(Permission, permission_id)
    if record is None:
        raise DomainError(status_code=404, detail="Permission not found")
    return record


async def handle_update_permission(
    *, session: AsyncSession, permission_id: int, body: PermissionUpdate
) -> Permission:
    """Partially update a permission. Requires admin:rbac_manage or an active superuser.

    Omitted fields remain unchanged. Description and category may be cleared with null.
    Key cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    record = await handle_read_permission(session=session, permission_id=permission_id)
    changes = body.model_dump(exclude_unset=True)
    if "key" in changes and changes["key"] is None:
        raise DomainError(status_code=422, detail="Required fields cannot be null")
    record.sqlmodel_update(changes)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise DomainError(status_code=409, detail="Permission key already exists")
    await session.refresh(record)
    return record


async def handle_delete_permission(
    *, session: AsyncSession, permission_id: int
) -> dict[str, Any]:
    """Delete a permission and its assignments. Requires admin:rbac_manage or an active superuser.

    Related users and roles are preserved. Returns 404 for an unknown ID.
    """
    record = await handle_read_permission(session=session, permission_id=permission_id)
    await session.delete(record)
    await session.commit()
    return {"message": "Permission deleted"}

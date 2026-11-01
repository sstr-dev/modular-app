"""Administrative OIDC configuration; credentials are never returned."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.modules.audit.models import AuditLog
from app.modules.auth.models import OIDCSettings
from app.modules.auth.oidc_schemas import (
    OIDCConfiguration,
    OIDCPublic,
    OIDCRole,
    OIDCUpdate,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.rbac.models import Role
from app.modules.users.models import User

router = APIRouter(prefix="/oidc", tags=["oidc"])
ReadOIDC = Annotated[User, Depends(require_permission("oidc:read"))]
WriteOIDC = Annotated[User, Depends(require_permission("oidc:write"))]


async def public_settings(session: AsyncSession, settings: OIDCSettings) -> OIDCPublic:
    roles = (await session.exec(select(Role).order_by(Role.name))).all()
    return OIDCPublic(
        **{name: getattr(settings, name) for name in OIDCConfiguration.model_fields},
        client_secret_set=settings.client_secret_enc is not None,
        available_roles=[OIDCRole(key=role.key, name=role.name) for role in roles],
    )


@router.get("/settings", response_model=OIDCPublic)
async def read_settings(session: SessionDep, _user: ReadOIDC) -> OIDCPublic:
    settings = await session.get(OIDCSettings, 1)
    return await public_settings(session, settings or OIDCSettings())


@router.put(
    "/settings",
    response_model=OIDCPublic,
    dependencies=[Depends(require_permission("oidc:read"))],
)
async def update_settings(
    body: OIDCUpdate, session: SessionDep, user: WriteOIDC
) -> OIDCPublic:
    """Replace settings; omitted secret is preserved, clearing requires an explicit flag."""
    keys = set((await session.exec(select(Role.key))).all())
    if any(
        key not in keys for roles in body.group_role_mapping.values() for key in roles
    ):
        raise HTTPException(422, "Group mapping contains unknown roles")
    settings = await session.get(OIDCSettings, 1) or OIDCSettings()
    if body.client_secret is not None:
        try:
            settings.set_client_secret(body.client_secret.get_secret_value())
        except ValueError:
            raise HTTPException(
                503, "OIDC secret encryption is not configured"
            ) from None
    elif body.clear_client_secret:
        settings.set_client_secret(None)
    for name, value in body.model_dump(
        mode="json", exclude={"client_secret", "clear_client_secret"}
    ).items():
        setattr(settings, name, value)
    session.add(settings)
    session.add(
        AuditLog(
            username=user.email,
            action="oidc.settings_updated",
            message="OIDC configuration updated",
        )
    )
    try:
        await commit(session)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return await public_settings(session, settings)

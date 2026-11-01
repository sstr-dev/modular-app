"""Administrative OIDC configuration; credentials are never returned."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.modules.app_settings.service import read_settings as read_app_settings
from app.modules.audit.models import AuditLog
from app.modules.auth.models import OIDCSettings
from app.modules.auth.oidc_links import router as links_router
from app.modules.auth.oidc_login import router as login_router
from app.modules.auth.oidc_schemas import (
    OIDCConfiguration,
    OIDCLoginProvider,
    OIDCLoginSettings,
    OIDCProviderList,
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


async def callback_template(session: AsyncSession, request: Request) -> str:
    settings = await read_app_settings(session)
    if settings.public_url:
        return (
            settings.public_url.rstrip("/")
            + get_app_settings().API_V1_STR
            + "/oidc/{slug}/callback"
        )
    return (
        str(request.url_for("read_settings")).removesuffix("/settings")
        + "/{slug}/callback"
    )


async def public_settings(
    session: AsyncSession, settings: OIDCSettings, request: Request
) -> OIDCPublic:
    roles = (await session.exec(select(Role).order_by(Role.name))).all()
    return OIDCPublic(
        id=settings.id,
        callback_url=(await callback_template(session, request)).replace(
            "{slug}", settings.slug
        ),
        **{name: getattr(settings, name) for name in OIDCConfiguration.model_fields},
        client_secret_set=settings.client_secret_enc is not None,
        available_roles=[OIDCRole(key=role.key, name=role.name) for role in roles],
    )


@router.get("/public-info", response_model=OIDCLoginSettings)
async def read_public_info(
    session: SessionDep, response: Response, request: Request
) -> OIDCLoginSettings:
    """Expose enabled providers in stable order for unauthenticated login buttons."""
    response.headers["Cache-Control"] = "no-store"
    if (await read_app_settings(session)).auth_mode == "disabled":
        return OIDCLoginSettings()
    rows = (
        await session.exec(
            select(
                OIDCSettings.id,
                OIDCSettings.slug,
                OIDCSettings.button_text,
                OIDCSettings.icon_url,
            )
            .where(OIDCSettings.enabled == True)  # noqa: E712
            .order_by(OIDCSettings.id)
        )
    ).all()
    start_template = (await callback_template(session, request)).removesuffix(
        "/callback"
    ) + "/start"
    providers = [
        OIDCLoginProvider(
            id=row.id,
            button_text=row.button_text,
            icon_url=row.icon_url,
            login_url=start_template.replace("{slug}", row.slug),
        )
        for row in rows
    ]
    return OIDCLoginSettings(enabled=bool(providers), providers=providers)


@router.get("/settings", response_model=OIDCPublic)
async def read_settings(
    session: SessionDep,
    _user: ReadOIDC,
    request: Request,
    provider_id: int = Query(default=1, ge=1),
) -> OIDCPublic:
    settings = await session.get(OIDCSettings, provider_id)
    if settings is None and provider_id != 1:
        raise HTTPException(404, "OIDC configuration not found")
    return await public_settings(session, settings or OIDCSettings(id=1), request)


@router.put(
    "/settings",
    response_model=OIDCPublic,
    dependencies=[Depends(require_permission("oidc:read"))],
)
async def update_settings(
    body: OIDCUpdate,
    session: SessionDep,
    user: WriteOIDC,
    request: Request,
    provider_id: int = Query(default=1, ge=1),
) -> OIDCPublic:
    """Replace settings; omitted secret is preserved, clearing requires an explicit flag."""
    settings = await session.get(OIDCSettings, provider_id) or OIDCSettings(
        id=provider_id
    )
    return await save_provider(body, session, user, request, settings)


async def save_provider(
    body: OIDCUpdate,
    session: AsyncSession,
    user: User,
    request: Request,
    settings: OIDCSettings,
) -> OIDCPublic:
    keys = set((await session.exec(select(Role.key))).all())
    if any(
        key not in keys for roles in body.group_role_mapping.values() for key in roles
    ):
        raise HTTPException(422, "Group mapping contains unknown roles")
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
        if name == "slug" and value is None:
            continue
        setattr(settings, name, value)
    session.add(settings)
    session.add(
        AuditLog(
            username=user.email,
            action="oidc.settings_updated",
            message="OIDC configuration saved",
        )
    )
    try:
        await commit(session)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return await public_settings(session, settings, request)


@router.get("/providers", response_model=OIDCProviderList)
async def list_providers(session: SessionDep, _user: ReadOIDC, request: Request):
    settings = (
        await session.exec(select(OIDCSettings).order_by(OIDCSettings.id))
    ).all()
    roles = (await session.exec(select(Role).order_by(Role.name))).all()
    return OIDCProviderList(
        callback_url_template=await callback_template(session, request),
        providers=[
            await public_settings(session, provider, request) for provider in settings
        ],
        available_roles=[OIDCRole(key=role.key, name=role.name) for role in roles],
    )


@router.post(
    "/providers",
    response_model=OIDCPublic,
    status_code=201,
    dependencies=[Depends(require_permission("oidc:read"))],
)
async def create_provider(
    body: OIDCUpdate, session: SessionDep, user: WriteOIDC, request: Request
):
    return await save_provider(body, session, user, request, OIDCSettings())


@router.get("/providers/{provider_id}", response_model=OIDCPublic)
async def read_provider(
    provider_id: int, session: SessionDep, _user: ReadOIDC, request: Request
):
    settings = await session.get(OIDCSettings, provider_id)
    if settings is None:
        raise HTTPException(404, "OIDC configuration not found")
    return await public_settings(session, settings, request)


@router.put(
    "/providers/{provider_id}",
    response_model=OIDCPublic,
    dependencies=[Depends(require_permission("oidc:read"))],
)
async def replace_provider(
    provider_id: int,
    body: OIDCUpdate,
    session: SessionDep,
    user: WriteOIDC,
    request: Request,
):
    settings = await session.get(OIDCSettings, provider_id)
    if settings is None:
        raise HTTPException(404, "OIDC configuration not found")
    return await save_provider(body, session, user, request, settings)


router.include_router(login_router)
router.include_router(links_router)

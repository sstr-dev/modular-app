"""Self-service external identities, authorized by a live local browser session."""

import secrets
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import HttpUrl, TypeAdapter
from sqlmodel import col, delete, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.modules.app_settings.service import read_settings as read_app_settings
from app.modules.audit.models import AuditLog
from app.modules.auth import oidc_login as flow
from app.modules.auth.dependencies import CurrentUser, TokenDep
from app.modules.auth.models import (
    OAuthIdentity,
    OIDCAuthState,
    OIDCRoleGrant,
    OIDCSettings,
    UserSession,
)
from app.modules.auth.oidc_schemas import (
    OIDCIdentities,
    OIDCLinkComplete,
    OIDCLinkStart,
    OIDCUnlinkResult,
)
from app.modules.users.models import User

router = APIRouter()


def issuer_key(value: str | None) -> str | None:
    try:
        return str(TypeAdapter(HttpUrl).validate_python(value))
    except ValueError:
        return None


async def browser_session(
    session: AsyncSession, user: User, token: str | None
) -> UserSession:
    if user.is_service_account or not token:
        raise HTTPException(403, "A personal login session is required")
    row = (
        await session.exec(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.token_hash == flow.digest(token),
                col(UserSession.revoked_at).is_(None),
                UserSession.expires_at > datetime.now(UTC),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(403, "A personal login session is required")
    return row


async def login_options(
    session: AsyncSession, user: User
) -> tuple[Sequence[OAuthIdentity], list[OIDCSettings], bool]:
    settings = await read_app_settings(session)
    identities = (
        await session.exec(
            select(OAuthIdentity)
            .where(OAuthIdentity.user_id == user.id)
            .order_by(col(OAuthIdentity.created_at))
        )
    ).all()
    providers = (
        await session.exec(
            select(OIDCSettings)
            .where(col(OIDCSettings.enabled).is_(True))
            .order_by(col(OIDCSettings.id))
        )
    ).all()
    available = (
        [
            provider
            for provider in providers
            if provider.issuer_url and provider.client_id
        ]
        if settings.auth_mode != "disabled"
        else []
    )
    password = bool(
        user.hashed_password
        and user.password_login_enabled
        and (
            user.is_superuser
            or (settings.password_login_enabled and settings.auth_mode != "disabled")
        )
    )
    return identities, available, password


def has_alternative(
    identity: OAuthIdentity,
    identities: Sequence[OAuthIdentity],
    providers: Sequence[OIDCSettings],
    password: bool,
) -> bool:
    issuers = {issuer_key(provider.issuer_url) for provider in providers} - {None}
    return password or any(
        other.id != identity.id and issuer_key(other.issuer) in issuers
        for other in identities
    )


@router.get("/identities", response_model=OIDCIdentities)
async def list_identities(
    session: SessionDep, user: CurrentUser, token: TokenDep
) -> Any:
    await browser_session(session, user, token)
    identities, providers, password = await login_options(session, user)
    return {
        "identities": [
            {
                "id": identity.id,
                "issuer": identity.issuer,
                "email": identity.provider_email,
                "email_verified": identity.provider_email_verified,
                "created_at": identity.created_at,
                "last_used_at": identity.last_used_at,
                "can_unlink": has_alternative(
                    identity, identities, providers, password
                ),
            }
            for identity in identities
        ],
        "providers": [
            {"slug": provider.slug, "button_text": provider.button_text}
            for provider in providers
        ],
    }


@router.post("/{slug}/link", response_model=OIDCLinkStart)
async def start_link(
    slug: str, session: SessionDep, user: CurrentUser, token: TokenDep, request: Request
) -> Any:
    local_session = await browser_session(session, user, token)
    provider = await flow.provider_for_login(session, slug)
    response = await flow.begin_login(session, provider, request, local_session.id)
    if "set-cookie" not in response.headers:
        raise HTTPException(502, "Unable to start provider authentication")
    return flow.no_store(
        JSONResponse(
            {"authorization_url": response.headers["location"]},
            headers={"Set-Cookie": response.headers["set-cookie"]},
        )
    )


@router.post("/identities/link/complete", response_model=OIDCLinkComplete)
async def complete_link(
    body: flow.CompleteLogin,
    session: SessionDep,
    user: CurrentUser,
    token: TokenDep,
    request: Request,
) -> Any:
    local_session = await browser_session(session, user, token)
    frontend = await flow.frontend_url(session, request)
    if request.headers.get("origin") != flow.origin(frontend):
        raise HTTPException(403, "Invalid linking origin")
    state = (
        await session.exec(
            select(OIDCAuthState).where(OIDCAuthState.state == body.code)
        )
    ).first()
    if not state or state.link_session_id != local_session.id or not state.link_claims:
        raise HTTPException(400, "Invalid or expired linking request")
    provider = await session.get(OIDCSettings, state.provider_id)
    if provider is None:
        raise HTTPException(400, "Invalid linking provider")
    await flow.provider_for_login(session, provider.slug)
    secure = urlsplit(state.redirect_uri).scheme == "https"
    cookie = flow.state_cookie(state.state, secure)
    if not secrets.compare_digest(
        request.cookies.get(cookie, ""), flow.binding(state, provider)
    ):
        raise HTTPException(400, "Invalid linking browser")
    # Serialize changes for this account, including concurrent unlink operations on SQLite.
    await session.exec(
        update(User)
        .where(col(User.id) == user.id)
        .values(is_active=User.is_active)
        .execution_options(synchronize_session=False)
    )
    now = datetime.now(UTC)
    result = await session.exec(
        update(OIDCAuthState)
        .where(
            col(OIDCAuthState.id) == state.id,
            col(OIDCAuthState.link_session_id) == local_session.id,
            col(OIDCAuthState.link_claims).is_not(None),
            col(OIDCAuthState.used_at) > now - flow.TICKET_TTL,
            col(OIDCAuthState.created_at) > now - flow.STATE_TTL,
        )
        .values(link_claims=None)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await session.rollback()
        raise HTTPException(400, "Invalid or expired linking request")
    try:
        identity = await flow.resolve_identity(
            session, provider, state.link_claims, link_user=user
        )
        session.add(
            AuditLog(
                username=user.email,
                action="oidc.identity_linked",
                message=f"Identity {identity.id} linked",
            )
        )
        await commit(session)
    except flow.FAILURES as exc:
        await session.rollback()
        raise HTTPException(
            409, "This provider identity cannot be linked to your account"
        ) from exc
    response = flow.no_store(JSONResponse({"id": str(identity.id)}))
    response.delete_cookie(
        cookie, path="/", secure=secure, httponly=True, samesite="lax"
    )
    return response


@router.delete("/identities/{identity_id}", response_model=OIDCUnlinkResult)
async def unlink_identity(
    identity_id: uuid.UUID, session: SessionDep, user: CurrentUser, token: TokenDep
) -> Any:
    local_session = await browser_session(session, user, token)
    await session.exec(
        update(User)
        .where(col(User.id) == user.id)
        .values(is_active=User.is_active)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(user)
    identities, providers, password = await login_options(session, user)
    identity = next((row for row in identities if row.id == identity_id), None)
    if identity is None:
        raise HTTPException(404, "Identity not found")
    if not has_alternative(identity, identities, providers, password):
        raise HTTPException(409, "Keep at least one usable login method")
    current_revoked = local_session.oauth_identity_id == identity.id
    await session.exec(
        update(UserSession)
        .where(col(UserSession.oauth_identity_id) == identity.id)
        .values(revoked_at=datetime.now(UTC))
    )
    all_providers = (await session.exec(select(OIDCSettings))).all()
    ids = [
        provider.id
        for provider in all_providers
        if issuer_key(provider.issuer_url) == issuer_key(identity.issuer)
    ]
    if ids:
        await session.exec(
            delete(OIDCRoleGrant).where(
                col(OIDCRoleGrant.user_id) == user.id,
                col(OIDCRoleGrant.provider_id).in_(ids),
            )
        )
    await session.delete(identity)
    session.add(
        AuditLog(
            username=user.email,
            action="oidc.identity_unlinked",
            message=f"Identity {identity_id} removed; related sessions revoked",
        )
    )
    await commit(session)
    return {"current_session_revoked": current_revoked}

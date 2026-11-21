"""Authorization-code OIDC login with PKCE and browser-bound, single-use handoff."""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx2
import jwt
from authlib.integrations.base_client import OAuthError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, EmailStr, Field, HttpUrl, TypeAdapter
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, delete, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.modules.app_settings.service import read_settings as read_app_settings
from app.modules.audit.models import AuditLog
from app.modules.auth.config import get_settings
from app.modules.auth.dependencies import get_client_ip
from app.modules.auth.models import (
    OAuthIdentity,
    OIDCAuthState,
    OIDCLoginTicket,
    OIDCRoleGrant,
    OIDCSettings,
    UserSession,
)
from app.modules.auth.schemas import Token
from app.modules.auth.service import create_user_session
from app.modules.rbac.models import Role
from app.modules.users.models import User

router = APIRouter()
logger = logging.getLogger(__name__)
STATE_TTL = timedelta(minutes=10)
TICKET_TTL = timedelta(seconds=60)
ALGORITHMS = {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"}
FAILURES = (
    ValueError,
    TypeError,
    KeyError,
    jwt.PyJWTError,
    httpx2.HTTPError,
    OAuthError,
    IntegrityError,
    DomainError,
)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def state_cookie(state: str, secure: bool = False) -> str:
    return ("__Host-" if secure else "") + "oidc_state_" + digest(state)[:24]


def ticket_cookie(code: str, secure: bool = False) -> str:
    return ("__Host-" if secure else "") + "oidc_finish_" + digest(code)[:24]


def binding(state: OIDCAuthState, provider: OIDCSettings) -> str:
    # Configuration changes invalidate in-flight logins, including issuer/client changes.
    config = provider.model_dump(mode="json", exclude={"created_at", "updated_at"})
    config["secret"] = provider.client_secret_enc
    data = (
        state.state
        + state.nonce
        + str(state.link_session_id)
        + json.dumps(config, sort_keys=True)
    )
    return hmac.new(
        get_settings().SECRET_KEY.get_secret_value().encode(),
        data.encode(),
        hashlib.sha256,
    ).hexdigest()


def origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


async def frontend_url(session: AsyncSession, request: Request) -> str:
    settings = await read_app_settings(session)
    return (settings.public_url or str(request.base_url)).rstrip("/")


def no_store[R: Response](response: R) -> R:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


async def failed(
    session: AsyncSession, request: Request, error: str = "oidc_failed"
) -> RedirectResponse:
    return no_store(
        RedirectResponse(
            (await frontend_url(session, request)) + "/login?error=" + error,
            status_code=302,
        )
    )


async def provider_for_login(session: AsyncSession, slug: str) -> OIDCSettings:
    provider = (
        await session.exec(select(OIDCSettings).where(OIDCSettings.slug == slug))
    ).first()
    if (
        (await read_app_settings(session)).auth_mode == "disabled"
        or not provider
        or not provider.enabled
    ):
        raise HTTPException(404, "OIDC login is unavailable")
    if (
        not provider.issuer_url
        or not provider.client_id
        or "openid" not in provider.scopes.split()
    ):
        raise HTTPException(503, "OIDC provider is not configured")
    return provider


def issuer_of(provider: OIDCSettings) -> str:
    """The provider's issuer URL; providers without one cannot log in."""
    if not provider.issuer_url:
        raise ValueError("Missing OIDC issuer")
    return provider.issuer_url


def saved_id(value: int | None) -> int:
    """Primary key of a stored row (set once it was flushed)."""
    if value is None:
        raise ValueError("Unsaved OIDC provider")
    return value


def endpoint(value: object, issuer: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Missing OIDC endpoint")
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise ValueError("Invalid OIDC endpoint")
    if urlsplit(issuer).scheme == "https" and parsed.scheme != "https":
        raise ValueError("OIDC endpoint must use HTTPS")
    return value


async def discover(provider: OIDCSettings) -> dict[str, Any]:
    issuer = issuer_of(provider)
    url = (
        provider.discovery_url
        or issuer.rstrip("/") + "/.well-known/openid-configuration"
    )
    async with httpx2.AsyncClient(timeout=10, follow_redirects=False) as client:
        response = await client.get(endpoint(url, issuer))
        response.raise_for_status()
        metadata = response.json()
    if not isinstance(metadata, dict) or TypeAdapter(HttpUrl).validate_python(
        metadata.get("issuer")
    ) != TypeAdapter(HttpUrl).validate_python(provider.issuer_url):
        raise ValueError("Discovery issuer mismatch")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        endpoint(metadata.get(key), issuer)
    if "code" not in metadata.get("response_types_supported", ["code"]):
        raise ValueError("Authorization code flow is unsupported")
    if "S256" not in metadata.get("code_challenge_methods_supported", ["S256"]):
        raise ValueError("PKCE S256 is unsupported")
    return metadata


def oauth_client(
    provider: OIDCSettings, metadata: dict[str, Any], redirect_uri: str
) -> AsyncOAuth2Client:
    secret = provider.get_client_secret()
    methods = metadata.get(
        "token_endpoint_auth_methods_supported", ["client_secret_basic"]
    )
    if secret:
        method = next(
            (m for m in ("client_secret_basic", "client_secret_post") if m in methods),
            None,
        )
    else:
        method = "none" if "none" in methods else None
    if not method:
        raise ValueError("Unsupported token endpoint authentication")
    return AsyncOAuth2Client(
        provider.client_id,
        secret,
        token_endpoint_auth_method=method,
        scope=provider.scopes,
        redirect_uri=redirect_uri,
        code_challenge_method="S256",
        timeout=10,
        follow_redirects=False,
    )


def check_at_hash(claims: dict[str, Any], access_token: object, algorithm: str) -> None:
    """OIDC Core 3.1.3.6: `at_hash` is the left half of the access token's hash."""
    if "at_hash" not in claims:
        return
    if not isinstance(access_token, str) or not access_token:
        raise ValueError("Access token missing for at_hash")
    digest = hashlib.new("sha" + algorithm[2:], access_token.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest[: len(digest) // 2]).rstrip(b"=")
    if not isinstance(claims["at_hash"], str) or not hmac.compare_digest(
        claims["at_hash"].encode(), expected
    ):
        raise ValueError("Access token hash mismatch")


async def verified_claims(
    provider: OIDCSettings, metadata: dict[str, Any], token: dict[str, Any], nonce: str
) -> dict[str, Any]:
    encoded = token.get("id_token")
    if not isinstance(encoded, str):
        raise ValueError("ID token missing")
    header = jwt.get_unverified_header(encoded)
    if header.get("crit"):
        raise ValueError("Unsupported critical JWT header")
    algorithm = header.get("alg")
    if algorithm not in ALGORITHMS or algorithm not in metadata.get(
        "id_token_signing_alg_values_supported", ["RS256"]
    ):
        raise ValueError("Unsupported ID token algorithm")
    async with httpx2.AsyncClient(timeout=10, follow_redirects=False) as client:
        response = await client.get(metadata["jwks_uri"])
        response.raise_for_status()
        jwks = response.json()
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise ValueError("Invalid JWKS")
        keys = [
            key
            for key in jwks["keys"]
            if isinstance(key, dict)
            and key.get("kty") == ("RSA" if algorithm.startswith("RS") else "EC")
            and key.get("use", "sig") == "sig"
            and "verify" in key.get("key_ops", ["verify"])
            and key.get("alg", algorithm) == algorithm
            and (not header.get("kid") or key.get("kid") == header["kid"])
        ]
        if len(keys) != 1:
            raise ValueError("Signing key is missing or ambiguous")
        claims = jwt.decode(
            encoded,
            jwt.PyJWK(keys[0], algorithm=algorithm).key,
            algorithms=[algorithm],
            audience=provider.client_id,
            issuer=metadata["issuer"],
            leeway=30,
            options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        )
        check_at_hash(claims, token.get("access_token"), algorithm)
        if not isinstance(claims.get("nonce"), str) or not secrets.compare_digest(
            claims["nonce"].encode(), nonce.encode()
        ):
            raise ValueError("Nonce mismatch")
        if not isinstance(claims.get("sub"), str) or not 1 <= len(claims["sub"]) <= 255:
            raise ValueError("Invalid subject")
        if (
            type(claims["iat"]) not in (int, float)
            or claims["iat"] > datetime.now(UTC).timestamp() + 30
        ):
            raise ValueError("Invalid issue time")
        audiences = claims.get("aud")
        if (isinstance(audiences, list) and len(audiences) > 1) or "azp" in claims:
            if claims.get("azp") != provider.client_id:
                raise ValueError("Authorized party mismatch")
        # UserInfo may contain email/groups omitted from the ID token. Its subject must match.
        if metadata.get("userinfo_endpoint") and (
            "email" not in claims or provider.groups_claim not in claims
        ):
            access_token = token.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                raise ValueError("Access token missing")
            response = await client.get(
                endpoint(metadata["userinfo_endpoint"], issuer_of(provider)),
                headers={"Authorization": "Bearer " + access_token},
            )
            response.raise_for_status()
            info = response.json()
            if not isinstance(info, dict) or info.get("sub") != claims["sub"]:
                raise ValueError("UserInfo subject mismatch")
            for key in {"email", "email_verified", "name", provider.groups_claim} - {
                "sub",
                "iss",
                "aud",
                "exp",
                "iat",
                "nonce",
                "azp",
            }:
                if key in info:
                    claims[key] = info[key]
    return claims


async def resolve_identity(
    session: AsyncSession,
    provider: OIDCSettings,
    claims: dict[str, Any],
    link_user: User | None = None,
) -> OAuthIdentity:
    identity = (
        await session.exec(
            select(OAuthIdentity).where(
                OAuthIdentity.issuer == claims["iss"],
                OAuthIdentity.subject == claims["sub"],
            )
        )
    ).first()
    email = None
    if claims.get("email") is not None:
        email = str(TypeAdapter(EmailStr).validate_python(claims["email"]))
        if len(email) > 255:
            raise ValueError("Email too long")
    verified = claims.get("email_verified") is True
    if identity:
        if link_user is not None and identity.user_id != link_user.id:
            raise ValueError("Identity already belongs to another account")
        user = await session.get(User, identity.user_id)
    elif link_user is not None:
        user = link_user
        identity = OAuthIdentity(
            user_id=user.id, issuer=claims["iss"], subject=claims["sub"]
        )
        session.add(identity)
        await session.flush()
    else:
        if not provider.auto_create_users or not verified or not email:
            raise ValueError("No linked user")
        # Never implicitly attach a provider identity to an existing password account.
        existing = (await session.exec(select(User).where(User.email == email))).first()
        if existing:
            raise ValueError("Existing account requires explicit identity linking")
        name = claims.get("name")
        user = User(
            email=email,
            full_name=name[:255] if isinstance(name, str) else None,
            hashed_password=None,
            password_login_enabled=False,
        )
        session.add(user)
        await session.flush()
        identity = OAuthIdentity(
            user_id=user.id, issuer=claims["iss"], subject=claims["sub"]
        )
        session.add(identity)
        await session.flush()
    if not user or not user.is_active or user.is_service_account:
        raise ValueError("Account is unavailable")
    identity.provider_email = email
    identity.provider_email_verified = verified
    session.add(identity)
    groups = claims.get(provider.groups_claim, [])
    if not isinstance(groups, list) or any(
        not isinstance(group, str) for group in groups
    ):
        raise ValueError("Invalid group claim")
    role_keys = {
        key for group in groups for key in provider.group_role_mapping.get(group, [])
    }
    roles = (
        (await session.exec(select(Role).where(col(Role.key).in_(role_keys)))).all()
        if role_keys
        else []
    )
    if len(roles) != len(role_keys):
        raise ValueError("Unknown mapped role")
    # Serializes role updates for concurrent logins on databases with row locks.
    await session.exec(select(User.id).where(User.id == user.id).with_for_update())
    await session.exec(
        delete(OIDCRoleGrant).where(
            col(OIDCRoleGrant.provider_id) == provider.id,
            col(OIDCRoleGrant.user_id) == user.id,
        )
    )
    session.add_all(
        [
            OIDCRoleGrant(
                provider_id=saved_id(provider.id), user_id=user.id, role_id=role_id
            )
            for role in roles
            if (role_id := role.id) is not None
        ]
    )
    return identity


@router.get("/{slug}/start", name="oidc_start")
async def start(slug: str, session: SessionDep, request: Request) -> Any:
    provider = await provider_for_login(session, slug)
    return await begin_login(session, provider, request)


async def valid_link_session(
    session: AsyncSession, session_id: uuid.UUID
) -> UserSession:
    record = (
        await session.exec(
            select(UserSession)
            .join(User, col(User.id) == col(UserSession.user_id))
            .where(
                UserSession.id == session_id,
                col(UserSession.revoked_at).is_(None),
                UserSession.expires_at > datetime.now(UTC),
                col(User.is_active).is_(True),
                col(User.is_service_account).is_(False),
            )
        )
    ).first()
    if record is None:
        raise ValueError("Linking session is no longer active")
    return record


async def begin_login(
    session: AsyncSession,
    provider: OIDCSettings,
    request: Request,
    link_session_id: uuid.UUID | None = None,
) -> Response:
    from app.modules.auth.oidc import callback_template

    redirect_uri = (await callback_template(session, request)).replace(
        "{slug}", provider.slug
    )
    if len(redirect_uri) > 500:
        raise HTTPException(503, "Callback URL is too long")
    state = OIDCAuthState(
        link_session_id=link_session_id,
        provider_id=provider.id,
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(64),
        redirect_uri=redirect_uri,
    )
    try:
        metadata = await discover(provider)
        async with oauth_client(provider, metadata, redirect_uri) as client:
            url, _ = client.create_authorization_url(
                metadata["authorization_endpoint"],
                state=state.state,
                nonce=state.nonce,
                code_verifier=state.code_verifier,
                response_mode="query",
            )
        now = datetime.now(UTC)
        await session.exec(
            delete(OIDCAuthState)
            .execution_options(synchronize_session=False)
            .where(col(OIDCAuthState.created_at) < now - STATE_TTL)
        )
        await session.exec(
            delete(OIDCLoginTicket)
            .execution_options(synchronize_session=False)
            .where(col(OIDCLoginTicket.expires_at) < now)
        )
        session.add(state)
        await commit(session)
        response = no_store(RedirectResponse(url, status_code=302))
        response.set_cookie(
            state_cookie(state.state, urlsplit(redirect_uri).scheme == "https"),
            binding(state, provider),
            max_age=600,
            httponly=True,
            secure=urlsplit(redirect_uri).scheme == "https",
            samesite="lax",
            path="/",
        )
        return response
    except FAILURES as exc:
        await session.rollback()
        logger.warning("OIDC start failed (%s)", type(exc).__name__)
        return await failed(session, request)


@router.get("/{slug}/callback", name="oidc_callback")
async def callback(slug: str, session: SessionDep, request: Request) -> Any:
    state_value = request.query_params.get("state", "")
    if not state_value or len(state_value) > 128:
        return await failed(session, request)
    state = (
        await session.exec(
            select(OIDCAuthState).where(OIDCAuthState.state == state_value)
        )
    ).first()
    cookie_secure = bool(state and urlsplit(state.redirect_uri).scheme == "https")
    linking = bool(state and state.link_session_id)
    try:
        provider = await provider_for_login(session, slug)
        if (
            not state
            or state.provider_id != provider.id
            or not secrets.compare_digest(
                request.cookies.get(state_cookie(state_value, cookie_secure), ""),
                binding(state, provider),
            )
        ):
            raise ValueError("Invalid browser state")
        if linking and state.link_session_id is not None:
            await valid_link_session(session, state.link_session_id)
        now = datetime.now(UTC)
        result = await session.exec(
            update(OIDCAuthState)
            .execution_options(synchronize_session=False)
            .where(
                col(OIDCAuthState.id) == state.id,
                col(OIDCAuthState.used_at).is_(None),
                col(OIDCAuthState.created_at) > now - STATE_TTL,
            )
            .values(used_at=now)
        )
        if result.rowcount != 1:
            raise ValueError("Expired or used state")
        await commit(session)
        code = request.query_params.get("code")
        if request.query_params.get("error") or not code or len(code) > 8192:
            raise ValueError("Authorization was not completed")
        metadata = await discover(provider)
        if request.query_params.get("iss", metadata["issuer"]) != metadata["issuer"]:
            raise ValueError("Authorization issuer mismatch")
        async with oauth_client(provider, metadata, state.redirect_uri) as client:
            token = await client.fetch_token(
                metadata["token_endpoint"],
                grant_type="authorization_code",
                code=code,
                code_verifier=state.code_verifier,
            )
        claims = await verified_claims(provider, metadata, token, state.nonce)
        if linking and state.link_session_id is not None:
            await valid_link_session(session, state.link_session_id)
            # Only verified identity/profile data is retained for the authenticated final step.
            state.used_at = datetime.now(UTC)
            state.link_claims = {
                key: claims[key]
                for key in {
                    "iss",
                    "sub",
                    "email",
                    "email_verified",
                    "name",
                    provider.groups_claim,
                }
                if key in claims
            }
            session.add(state)
            await commit(session)
            frontend = await frontend_url(session, request)
            return no_store(
                RedirectResponse(
                    frontend + "/settings?tab=oidc#oidc_link=" + state.state,
                    status_code=302,
                )
            )
        identity = await resolve_identity(session, provider, claims)
        code, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        session.add(
            OIDCLoginTicket(
                code_hash=digest(code),
                browser_hash=digest(browser),
                provider_id=saved_id(provider.id),
                identity_id=identity.id,
                expires_at=datetime.now(UTC) + TICKET_TTL,
            )
        )
        await commit(session)
        frontend = await frontend_url(session, request)
        response = no_store(
            RedirectResponse(frontend + "/login#oidc_code=" + code, status_code=302)
        )
        response.set_cookie(
            ticket_cookie(code, cookie_secure),
            browser,
            max_age=60,
            httponly=True,
            secure=urlsplit(state.redirect_uri).scheme == "https",
            samesite="lax",
            path="/",
        )
    except (*FAILURES, HTTPException) as exc:
        await session.rollback()
        logger.warning("OIDC callback failed (%s)", type(exc).__name__)
        if linking:
            response = no_store(
                RedirectResponse(
                    (await frontend_url(session, request))
                    + "/settings?tab=oidc#oidc_error=failed",
                    status_code=302,
                )
            )
        else:
            response = await failed(session, request)
    if state:
        response.delete_cookie(
            state_cookie(state_value, cookie_secure),
            path="/",
            secure=cookie_secure,
            httponly=True,
            samesite="lax",
        )
    return response


class CompleteLogin(BaseModel):
    code: str = Field(min_length=40, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/complete", response_model=Token)
async def complete(body: CompleteLogin, session: SessionDep, request: Request) -> Any:
    frontend = await frontend_url(session, request)
    if request.headers.get("origin") != origin(frontend):
        raise HTTPException(403, "Invalid login origin")
    cookie_secure = urlsplit(frontend).scheme == "https"
    browser = request.cookies.get(ticket_cookie(body.code, cookie_secure), "")
    now = datetime.now(UTC)
    ticket = await session.get(OIDCLoginTicket, digest(body.code))
    if (
        not ticket
        or not browser
        or not secrets.compare_digest(ticket.browser_hash, digest(browser))
    ):
        raise HTTPException(400, "Invalid or expired login")
    provider = await session.get(OIDCSettings, ticket.provider_id)
    if not provider:
        raise HTTPException(400, "Invalid or expired login")
    await provider_for_login(session, provider.slug)
    identity = await session.get(OAuthIdentity, ticket.identity_id)
    user = await session.get(User, identity.user_id) if identity else None
    if identity is None or not user or not user.is_active or user.is_service_account:
        raise HTTPException(400, "Account is unavailable")
    if TypeAdapter(HttpUrl).validate_python(identity.issuer) != TypeAdapter(
        HttpUrl
    ).validate_python(provider.issuer_url):
        raise HTTPException(400, "Provider configuration changed")
    result = await session.exec(
        update(OIDCLoginTicket)
        .execution_options(synchronize_session=False)
        .where(
            col(OIDCLoginTicket.code_hash) == ticket.code_hash,
            col(OIDCLoginTicket.used_at).is_(None),
            col(OIDCLoginTicket.expires_at) > now,
        )
        .values(used_at=now)
    )
    if result.rowcount != 1:
        await session.rollback()
        raise HTTPException(400, "Invalid or expired login")
    session.add(
        AuditLog(
            username=user.email,
            action="login_success",
            message=f"OIDC provider {provider.slug}",
        )
    )
    token = await create_user_session(
        session,
        user,
        identity=identity,
        client_ip=get_client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
    )
    await domain_events.publish(
        session, "auth.login_succeeded", domain_events.UserLoggedIn(user_id=user.id)
    )
    response = no_store(JSONResponse({"access_token": token, "token_type": "bearer"}))
    response.delete_cookie(
        ticket_cookie(body.code, cookie_secure),
        path="/",
        secure=cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response

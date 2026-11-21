import hashlib
import logging
import uuid
from asyncio import to_thread as run_in_threadpool
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlmodel import col, or_, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events, security
from app.core.database import commit
from app.core.security import verify_password_async
from app.modules.audit import service as audit_service
from app.modules.auth.config import get_settings
from app.modules.auth.exceptions import DomainError
from app.modules.auth.models import OAuthIdentity, UserSession
from app.modules.auth.schemas import NewPassword, UserSessionPublic
from app.modules.notifications import schemas as notifications_schemas
from app.modules.notifications import service as notifications_service
from app.modules.notifications.settings import mail_config
from app.modules.users import models as users_models
from app.modules.users import schemas as users_schemas
from app.modules.users import service as users_service

logger = logging.getLogger(__name__)

DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$MjQyZWE1MzBjYjJlZTI0Yw$YTU4NGM5ZTZmYjE2NzZlZjY0ZWY3ZGRkY2U2OWFjNjk"


async def authenticate(
    *, session: AsyncSession, email: str, password: str
) -> users_models.User | None:
    db_user = await users_service.get_user_by_email(session=session, email=email)
    if not db_user or not db_user.password_login_enabled or not db_user.hashed_password:
        await verify_password_async(password, DUMMY_HASH)
        return None
    verified, updated_password_hash = await verify_password_async(
        password, db_user.hashed_password
    )
    if not verified:
        return None
    if updated_password_hash:
        db_user.hashed_password = updated_password_hash
        session.add(db_user)
        await commit(session)
        await session.refresh(db_user)
    return db_user


def generate_password_reset_token(email: str) -> str:
    delta = timedelta(hours=get_settings().EMAIL_RESET_TOKEN_EXPIRE_HOURS)
    now = datetime.now(UTC)
    expires = now + delta
    exp = expires.timestamp()
    encoded_jwt = jwt.encode(
        {"exp": exp, "nbf": now, "sub": email},
        get_settings().SECRET_KEY.get_secret_value(),
        algorithm=security.ALGORITHM,
    )
    return encoded_jwt


def verify_password_reset_token(token: str) -> str | None:
    try:
        decoded_token = jwt.decode(
            token,
            get_settings().SECRET_KEY.get_secret_value(),
            algorithms=[security.ALGORITHM],
        )
        return str(decoded_token["sub"])
    except jwt.PyJWTError:
        return None


async def handle_login_access_token(
    *,
    client_ip: str,
    session: AsyncSession,
    email: str,
    password: str,
    user_agent: str = "",
) -> dict[str, Any]:
    """
    OAuth2 compatible token login, get an access token for future requests
    """
    from app.modules.app_settings.service import read_settings

    settings = await read_settings(session)
    user = await authenticate(session=session, email=email, password=password)
    if (
        user
        and not user.is_superuser
        and (settings.auth_mode == "disabled" or not settings.password_login_enabled)
    ):
        raise DomainError(status_code=403, detail="Password login is disabled")
    if not user:
        await audit_service.write_audit_log(
            session,
            username=email,
            action="login_failed",
            client_ip=client_ip,
            message="Incorrect email or password",
            severity="ERROR",
        )
        raise DomainError(status_code=400, detail="Incorrect email or password")
    elif not user.is_active:
        await audit_service.write_audit_log(
            session,
            username=email,
            action="login_failed",
            client_ip=client_ip,
            message="Inactive user",
            severity="ERROR",
        )
        raise DomainError(status_code=400, detail="Inactive user")
    await audit_service.write_audit_log(
        session, username=email, action="login_success", client_ip=client_ip
    )
    token = await create_user_session(
        session, user, client_ip=client_ip, user_agent=user_agent
    )
    await domain_events.publish(
        session, "auth.login_succeeded", domain_events.UserLoggedIn(user_id=user.id)
    )
    return {"access_token": token}


def handle_test_token(*, current_user: users_models.User) -> Any:
    """
    Test access token
    """
    return current_user


async def handle_recover_password(
    *, email: str, session: AsyncSession
) -> dict[str, Any]:
    """
    Password Recovery
    """
    user = await users_service.get_user_by_email(session=session, email=email)
    if user and user.password_login_enabled and user.hashed_password:
        config = await mail_config(session)
        if not config.enabled:
            logger.warning("Password recovery requested, but email is not configured")
            return {
                "message": "If that email is registered, we sent a password recovery link"
            }
        password_reset_token = generate_password_reset_token(email=email)
        email_data = await run_in_threadpool(
            notifications_service.generate_reset_password_email,
            email_to=user.email,
            email=email,
            token=password_reset_token,
            valid_hours=get_settings().EMAIL_RESET_TOKEN_EXPIRE_HOURS,
        )
        await run_in_threadpool(
            notifications_service.send_email,
            email_to=user.email,
            subject=email_data.subject,
            html_content=email_data.html_content,
            config=config,
        )
    return {"message": "If that email is registered, we sent a password recovery link"}


async def handle_reset_password(
    *, session: AsyncSession, body: NewPassword
) -> dict[str, Any]:
    """
    Reset password
    """
    email = verify_password_reset_token(token=body.token)
    if not email:
        raise DomainError(status_code=400, detail="Invalid token")
    user = await users_service.get_user_by_email(session=session, email=email)
    if not user or not user.password_login_enabled or not user.hashed_password:
        raise DomainError(status_code=400, detail="Invalid token")
    elif not user.is_active:
        raise DomainError(status_code=400, detail="Inactive user")
    user_in_update = users_schemas.UserUpdate(password=body.new_password)
    await users_service.update_user(
        session=session, db_user=user, user_in=user_in_update
    )
    return {"message": "Password updated successfully"}


async def handle_recover_password_html_content(
    *, email: str, session: AsyncSession
) -> notifications_schemas.EmailData:
    """
    HTML Content for Password Recovery
    """
    user = await users_service.get_user_by_email(session=session, email=email)
    if not user:
        raise DomainError(
            status_code=404,
            detail="The user with this username does not exist in the system.",
        )
    password_reset_token = generate_password_reset_token(email=email)
    email_data = await run_in_threadpool(
        notifications_service.generate_reset_password_email,
        email_to=user.email,
        email=email,
        token=password_reset_token,
        valid_hours=get_settings().EMAIL_RESET_TOKEN_EXPIRE_HOURS,
    )
    return email_data


def create_access_token(
    subject: object, expires_delta: timedelta, *, session_id: uuid.UUID
) -> str:
    now = datetime.now(UTC)
    expires = now + expires_delta
    return jwt.encode(
        {
            "iat": now,
            "exp": expires,
            # Unique per token: a refresh never yields the same token string.
            "jti": uuid.uuid4().hex,
            "sub": str(subject),
            "sid": str(session_id),
            "purpose": "access",
        },
        get_settings().SECRET_KEY.get_secret_value(),
        algorithm=security.ALGORITHM,
    )


async def create_user_session(
    session: AsyncSession,
    user: users_models.User,
    *,
    client_ip: str = "",
    user_agent: str = "",
    identity: OAuthIdentity | None = None,
) -> str:
    """Issue a session only after the caller has verified the login credentials."""
    if not user.is_active or (identity is not None and identity.user_id != user.id):
        raise DomainError(status_code=400, detail="Invalid login identity")
    now = datetime.now(UTC)
    lifetime = timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    session_id = uuid.uuid4()
    token = create_access_token(user.id, lifetime, session_id=session_id)
    session.add(
        UserSession(
            id=session_id,
            user_id=user.id,
            oauth_identity_id=identity.id if identity is not None else None,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            created_at=now,
            last_used_at=now,
            expires_at=now + lifetime,
            ip_address=client_ip[:50] or None,
            user_agent=user_agent[:500] or None,
        )
    )
    user.last_login_at = now
    session.add(user)
    if identity is not None:
        identity.last_used_at = now
        session.add(identity)
    await commit(session)
    return token


# A refreshed token is issued once the current one is this old; the old one
# stays valid for REFRESH_GRACE.
REFRESH_AFTER = timedelta(hours=1)
REFRESH_GRACE = timedelta(minutes=2)


async def refresh_user_session(
    session: AsyncSession, user: users_models.User, token: str
) -> str:
    """Sliding session: a fresh token with the full lifetime for the same
    session. Returns the given token while it is younger than REFRESH_AFTER
    (and when it was already replaced, so a second tab keeps its newer one)."""
    now = datetime.now(UTC)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = (
        await session.exec(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.token_hash == token_hash,
            )
        )
    ).first()
    if row is None:
        return token  # an older token in its grace time
    try:
        issued = jwt.decode(
            token,
            get_settings().SECRET_KEY.get_secret_value(),
            algorithms=[security.ALGORITHM],
        ).get("iat")
    except jwt.PyJWTError:
        issued = None
    if issued is not None and now - datetime.fromtimestamp(issued, UTC) < REFRESH_AFTER:
        return token
    lifetime = timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    fresh = create_access_token(user.id, lifetime, session_id=row.id)
    row.previous_token_hash = token_hash
    row.previous_valid_until = now + REFRESH_GRACE
    row.token_hash = hashlib.sha256(fresh.encode()).hexdigest()
    row.expires_at = now + lifetime
    row.last_used_at = now
    session.add(row)
    await commit(session)
    return fresh


async def list_user_sessions(
    session: AsyncSession, user: users_models.User, token: str | None
) -> list[UserSessionPublic]:
    rows = (
        await session.exec(
            select(UserSession)
            .where(
                UserSession.user_id == user.id,
                col(UserSession.revoked_at).is_(None),
                UserSession.expires_at > datetime.now(UTC),
            )
            .order_by(col(UserSession.created_at).desc())
        )
    ).all()
    current_hash = hashlib.sha256(token.encode()).hexdigest() if token else None
    return [
        UserSessionPublic.model_validate(row).model_copy(
            update={"current": row.token_hash == current_hash}
        )
        for row in rows
    ]


async def revoke_user_session(
    session: AsyncSession, user: users_models.User, session_id: uuid.UUID
) -> None:
    result = await session.exec(
        update(UserSession)
        .where(
            col(UserSession.id) == session_id,
            col(UserSession.user_id) == user.id,
        )
        .values(revoked_at=datetime.now(UTC))
    )
    if result.rowcount != 1:
        raise DomainError(status_code=404, detail="Session not found")
    await commit(session)


async def logout(session: AsyncSession, user: users_models.User, token: str) -> None:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    row = (
        await session.exec(
            select(UserSession).where(
                UserSession.user_id == user.id,
                or_(
                    UserSession.token_hash == token_hash,
                    UserSession.previous_token_hash == token_hash,
                ),
            )
        )
    ).first()
    if row is None:
        raise DomainError(status_code=404, detail="Session not found")
    await revoke_user_session(session, user, row.id)

from asyncio import to_thread as run_in_threadpool
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt.exceptions import InvalidTokenError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events, security
from app.core.database import commit
from app.core.security import verify_password_async
from app.modules.audit import service as audit_service
from app.modules.auth.config import get_settings
from app.modules.auth.exceptions import DomainError
from app.modules.auth.schemas import NewPassword
from app.modules.notifications import schemas as notifications_schemas
from app.modules.notifications import service as notifications_service
from app.modules.users import models as users_models
from app.modules.users import schemas as users_schemas
from app.modules.users import service as users_service

DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$MjQyZWE1MzBjYjJlZTI0Yw$YTU4NGM5ZTZmYjE2NzZlZjY0ZWY3ZGRkY2U2OWFjNjk"


async def authenticate(
    *, session: AsyncSession, email: str, password: str
) -> users_models.User | None:
    db_user = await users_service.get_user_by_email(session=session, email=email)
    if not db_user or not db_user.password_login_enabled:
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
    except InvalidTokenError:
        return None


async def handle_login_access_token(
    *, client_ip: str, session: AsyncSession, email: str, password: str
) -> dict[str, Any]:
    """
    OAuth2 compatible token login, get an access token for future requests
    """
    user = await authenticate(session=session, email=email, password=password)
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
    access_token_expires = timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(user.id, expires_delta=access_token_expires)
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
    if user:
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
    if not user:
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


def create_access_token(subject: object, expires_delta: timedelta) -> str:
    expires = datetime.now(UTC) + expires_delta
    return jwt.encode(
        {"exp": expires, "sub": str(subject)},
        get_settings().SECRET_KEY.get_secret_value(),
        algorithm=security.ALGORITHM,
    )

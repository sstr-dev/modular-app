import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from pydantic import ValidationError
from sqlmodel import and_, col, or_, select, update

from app.core import security
from app.core.config import get_app_settings
from app.core.dependencies import SessionDep as SessionDep
from app.modules.api_keys import service as api_keys_service
from app.modules.auth.config import get_settings
from app.modules.auth.models import UserSession
from app.modules.auth.schemas import TokenPayload
from app.modules.users import models as users_models

logger = logging.getLogger(__name__)
reusable_oauth2 = OAuth2PasswordBearer(
    tokenUrl=f"{get_app_settings().API_V1_STR}/login/access-token", auto_error=False
)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_client_ip(request: Request) -> str:
    """Resolve the real client IP, accounting for the Traefik reverse proxy
    this app runs behind in production (docker-compose.traefik.yml) — without
    this, request.client.host would resolve to Traefik's docker-network peer
    address rather than the caller's real IP."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else ""


TokenDep = Annotated[str | None, Depends(reusable_oauth2)]
ApiKeyDep = Annotated[str | None, Depends(api_key_header)]


async def get_current_user(
    session: SessionDep, request: Request, token: TokenDep, api_key: ApiKeyDep
) -> users_models.User:
    if api_key:
        db_key = await api_keys_service.authenticate_api_key(session, api_key)
        if not db_key:
            raise HTTPException(status_code=401, detail="Invalid or expired API key")
        user = await session.get(users_models.User, db_key.user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if not user.is_active:
            raise HTTPException(status_code=400, detail="Inactive user")
        client_ip = get_client_ip(request)
        if not api_keys_service.ip_allowed(db_key.allowed_ips, client_ip):
            raise HTTPException(
                status_code=403, detail="API key not permitted from this IP address"
            )
        await api_keys_service.touch_last_used(session, db_key)
        if db_key.role == "read_only" and request.method not in (
            "GET",
            "HEAD",
            "OPTIONS",
        ):
            raise HTTPException(status_code=403, detail="This API key is read-only")
        return user
    if token:
        try:
            payload = jwt.decode(
                token,
                get_settings().SECRET_KEY.get_secret_value(),
                algorithms=[security.ALGORITHM],
                options={"require": ["exp", "sub"]},
            )
            token_data = TokenPayload(**payload)
            user_id = uuid.UUID(token_data.sub or "")
        except jwt.PyJWTError, ValidationError, ValueError, TypeError:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Could not validate credentials",
            )
        user = await session.get(users_models.User, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if not user.is_active:
            raise HTTPException(status_code=400, detail="Inactive user")
        now = datetime.now(UTC)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        valid_session = (
            await session.exec(
                select(UserSession.id).where(
                    UserSession.id == token_data.sid,
                    UserSession.user_id == user.id,
                    or_(
                        UserSession.token_hash == token_hash,
                        # Replaced by a refresh moments ago.
                        and_(
                            col(UserSession.previous_token_hash) == token_hash,
                            col(UserSession.previous_valid_until) > now,
                        ),
                    ),
                    col(UserSession.revoked_at).is_(None),
                    UserSession.expires_at > now,
                )
            )
        ).first()
        if valid_session is None:
            raise HTTPException(status_code=403, detail="Session expired or revoked")
        await session.exec(
            update(UserSession)
            .where(
                col(UserSession.id) == valid_session,
                or_(
                    col(UserSession.last_used_at).is_(None),
                    col(UserSession.last_used_at) < now - timedelta(seconds=60),
                ),
            )
            .values(last_used_at=now)
        )
        await session.commit()
        return user
    raise HTTPException(status_code=401, detail="Not authenticated")


CurrentUser = Annotated[users_models.User, Depends(get_current_user)]


async def get_current_active_superuser(current_user: CurrentUser) -> users_models.User:
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403, detail="The user doesn't have enough privileges"
        )
    return current_user

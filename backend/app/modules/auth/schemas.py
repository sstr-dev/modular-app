import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.schemas import Schema


class Token(Schema):
    access_token: str
    token_type: str = "bearer"


class TokenPayload(Schema):
    sub: str
    sid: uuid.UUID
    purpose: Literal["access"]


class NewPassword(Schema):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class UserSessionPublic(Schema):
    id: uuid.UUID
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime
    revoked_at: datetime | None
    user_agent: str | None
    ip_address: str | None
    name: str | None
    current: bool = False

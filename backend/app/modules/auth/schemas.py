from pydantic import Field

from app.core.schemas import Schema


class Token(Schema):
    access_token: str
    token_type: str = "bearer"


class TokenPayload(Schema):
    sub: str | None = None


class NewPassword(Schema):
    token: str
    new_password: str = Field(min_length=8, max_length=128)

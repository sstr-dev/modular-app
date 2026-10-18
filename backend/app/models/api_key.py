import ipaddress
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import field_validator, model_validator
from sqlalchemy import String
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from .user import User


# API Keys (service-account auth for MCP / machine clients)
def _validate_allowed_ips(value: str) -> str:
    entries = [e.strip() for e in value.split(",")]
    entries = [e for e in entries if e]
    if not entries:
        raise ValueError(
            "allowed_ips must contain at least one CIDR (use '0.0.0.0/0' to allow all)"
        )
    for entry in entries:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValueError(f"Invalid CIDR '{entry}' in allowed_ips: {exc}") from exc
    return ",".join(entries)


class ApiKeyBase(SQLModel):
    name: str = ""
    is_active: bool = True
    expires_at: datetime | None = None
    role: Literal["read_only", "read_write"] = "read_write"
    allowed_ips: str = "0.0.0.0/0"

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, v: str) -> str:
        return _validate_allowed_ips(v)


class ApiKeyCreate(SQLModel):
    name: str = ""
    expires_at: datetime | None = None
    user_id: uuid.UUID | None = None
    role: Literal["read_only", "read_write"] = "read_write"
    allowed_ips: str = "0.0.0.0/0"

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, v: str) -> str:
        return _validate_allowed_ips(v)


class ApiKeyUpdate(SQLModel):
    name: str | None = None
    is_active: bool | None = None
    expires_at: datetime | None = None
    role: Literal["read_only", "read_write"] | None = None
    allowed_ips: str | None = None

    # These fields are `X | None = None` so an *omitted* key means "leave
    # unchanged" (see exclude_unset=True in crud.update_api_key). But an
    # explicit `null` in the request body is indistinguishable from that at
    # the type level and would otherwise reach a NOT NULL DB column. Reject
    # it here with a clean 422 instead of an unhandled IntegrityError.
    @model_validator(mode="before")
    @classmethod
    def reject_explicit_null_for_required_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for field in ("name", "is_active", "role", "allowed_ips"):
                if field in data and data[field] is None:
                    raise ValueError(
                        f"'{field}' cannot be null; omit it to leave unchanged"
                    )
        return data

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _validate_allowed_ips(v)


class ApiKey(ApiKeyBase, table=True):
    __tablename__ = "apikey"

    id: int | None = Field(default=None, primary_key=True)
    prefix: str = Field(index=True)
    hashed_key: str
    user_id: uuid.UUID = Field(foreign_key="user.id", nullable=False, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_used_at: datetime | None = None
    role: Literal["read_only", "read_write"] = Field(
        default="read_write", sa_type=String
    )
    allowed_ips: str = Field(default="0.0.0.0/0", sa_type=String)
    user: User = Relationship(back_populates="api_keys")


class ApiKeyCreateResponse(ApiKeyBase):
    id: int
    prefix: str
    key: str
    created_at: datetime


class ApiKeyPublic(ApiKeyBase):
    id: int
    prefix: str
    user_id: uuid.UUID
    created_at: datetime
    last_used_at: datetime | None = None


class ApiKeysPublic(SQLModel):
    data: list[ApiKeyPublic]
    count: int

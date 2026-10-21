import ipaddress
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, field_validator, model_validator

from app.core.schemas import Schema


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


class ApiKeyBase(Schema):
    name: str = ""
    is_active: bool = True
    expires_at: datetime | None = None
    role: Literal["read_only", "read_write"] = "read_write"
    allowed_ips: str = "0.0.0.0/0"

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, v: str) -> str:
        return _validate_allowed_ips(v)


class OwnApiKeyCreate(Schema):
    """Create a personal key; ownership is set by the authenticated user."""

    model_config = ConfigDict(extra="forbid")
    name: str = ""
    expires_at: datetime | None = None
    role: Literal["read_only", "read_write"] = "read_write"
    allowed_ips: str = "0.0.0.0/0"

    @field_validator("allowed_ips")
    @classmethod
    def validate_allowed_ips(cls, v: str) -> str:
        return _validate_allowed_ips(v)


class ApiKeyCreate(OwnApiKeyCreate):
    model_config = ConfigDict(extra="ignore")
    user_id: uuid.UUID | None = None


class ApiKeyUpdate(Schema):
    name: str | None = None
    is_active: bool | None = None
    expires_at: datetime | None = None
    role: Literal["read_only", "read_write"] | None = None
    allowed_ips: str | None = None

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


class ApiKeysPublic(Schema):
    data: list[ApiKeyPublic]
    count: int

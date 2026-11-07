from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.core.schemas import STRICT_RESPONSE_SCHEMA


class AppSettingsValues(BaseModel):
    model_config = ConfigDict(
        extra="forbid", from_attributes=True, **STRICT_RESPONSE_SCHEMA
    )
    app_name: str = Field(default="Apps", min_length=1, max_length=100)
    public_url: HttpUrl | None = Field(default=None, max_length=500)
    default_language: str = Field(
        default="en",
        min_length=2,
        max_length=35,
        pattern=r"^[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*$",
    )
    default_timezone: str = Field(default="UTC", max_length=100)
    registration_enabled: bool = True
    auth_mode: Literal["required", "optional", "disabled"] = "required"
    password_login_enabled: bool = True

    @field_validator("app_name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("App name must not be blank")
        return value.strip()

    @field_validator("public_url")
    @classmethod
    def clean_public_url(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value and (
            value.username or value.password or value.query or value.fragment
        ):
            raise ValueError(
                "Public URL must not contain credentials, query or fragment"
            )
        return value

    @field_validator("default_timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Unknown timezone") from exc
        return value

"""Persisted application settings, distinct from process/environment configuration."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, Column, DateTime
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class AppSettings(ORMModel, table=True):
    __tablename__ = "app_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_app_settings_singleton"),
        CheckConstraint(
            "auth_mode IN ('required', 'optional', 'disabled')",
            name="ck_app_settings_auth_mode",
        ),
    )
    id: int = Field(default=1, primary_key=True)
    app_name: str = Field(default="Apps", max_length=100)
    public_url: str | None = Field(default=None, max_length=500)
    default_language: str = Field(default="en", max_length=35)
    default_timezone: str = Field(default="UTC", max_length=100)
    registration_enabled: bool = True
    auth_mode: str = Field(default="required", max_length=16)
    password_login_enabled: bool = True


class ModuleSetting(ORMModel, table=True):
    """Settings of one module section, edited in the UI.

    `values` holds plain fields, `secrets` Fernet tokens (DB_ENC_KEY) per field.
    Each section validates its row with its own schema, so new fields need no
    migration. Environment variables take precedence over stored values.
    """

    __tablename__ = "module_settings"
    module: str = Field(primary_key=True, max_length=64)
    values: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    secrets: dict[str, str] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_by: str | None = Field(default=None, max_length=255)

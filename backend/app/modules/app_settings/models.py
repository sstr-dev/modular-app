"""Persisted application settings, distinct from process/environment configuration."""

from sqlalchemy import CheckConstraint
from sqlmodel import Field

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

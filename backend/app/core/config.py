"""Shared configuration foundations and lazily loaded infrastructure settings."""

import base64
import binascii
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = PROJECT_ROOT / ".env"


def http_url(value: str | None) -> str | None:
    """Validator for base URLs of other services: HTTP(S), no trailing slash."""
    if value and not value.startswith(("http://", "https://")):
        raise ValueError("Use an HTTP(S) URL")
    return value.rstrip("/") if value else value


class ModuleSettings(BaseSettings):
    """Common loading rules; domain settings inherit this base separately."""

    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )


class AppSettings(ModuleSettings):
    """Application-wide HTTP, frontend and logging configuration."""

    PROJECT_NAME: str
    # Set by the container build (APP_VERSION / APP_REVISION build arguments).
    APP_VERSION: str = Field(default="dev", max_length=64)
    APP_REVISION: str | None = Field(default=None, max_length=64)
    FASTAPI_ENV: Literal["development", "test", "staging", "production"] | None = None
    DEBUG: bool = False
    API_V1_STR: str = "/api/v1"
    CORS_ORIGINS: str = ""
    SERVE_FRONTEND: bool = False
    SERVE_FRONTEND_PATH: Path | None = None
    SENTRY_DSN: HttpUrl | None = None

    LOG_LEVEL: str = "INFO"
    UVICORN_ACCESS_LOG_LEVEL: str = "WARNING"
    SQLALCHEMY_LOG_LEVEL: str = "WARNING"
    ALEMBIC_LOG_LEVEL: str = "WARNING"
    LOG_FORMAT: Literal["json", "text"] = "json"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def all_cors_origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.CORS_ORIGINS.split(",")
            if origin.strip()
        ]


class DatabaseSettings(ModuleSettings):
    """Async database connection configuration, independent of domain settings."""

    DATABASE_URL: str = Field(repr=False)
    SQLALCHEMY_ECHO: bool = False

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except (ArgumentError, ValueError, TypeError) as exc:
            raise ValueError("Invalid database URL") from exc
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
            url = url.set(drivername="postgresql+psycopg")
            if not url.host or not url.database:
                raise ValueError("PostgreSQL requires a host and database")
            if url.password == "changethis":
                raise ValueError("Configure a non-default database password")
        elif url.drivername in {"sqlite", "sqlite+pysqlite", "sqlite+aiosqlite"}:
            url = url.set(drivername="sqlite+aiosqlite")
            if url.host or url.username or url.password or url.port:
                raise ValueError("SQLite requires a file path or :memory:")
        else:
            raise ValueError("Use PostgreSQL with psycopg or SQLite with aiosqlite")
        return url.render_as_string(hide_password=False)


class EncryptionSettings(ModuleSettings):
    """Settings for encryption."""

    model_config = SettingsConfigDict(hide_input_in_errors=True)

    # Encryption key for database encryption (Fernet, 32 bytes encoded as URL-safe Base64 or hex)
    DB_ENC_KEY: SecretStr | None = None
    # Encryption key for OIDC client_secret storage (Fernet, 32 bytes encoded as URL-safe Base64 or hex)
    OIDC_ENC_KEY: SecretStr | None = None

    @field_validator("DB_ENC_KEY", "OIDC_ENC_KEY")
    @classmethod
    def validate_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value()
        if len(raw) == 64 and all(char in "0123456789abcdefABCDEF" for char in raw):
            return SecretStr(
                base64.urlsafe_b64encode(bytes.fromhex(raw)).decode("ascii")
            )
        try:
            decoded = base64.b64decode(raw, altchars=b"-_", validate=True)
        except ValueError, binascii.Error:
            raise ValueError(
                "Encryption key must be URL-safe Base64 encoding of 32 bytes or 64 hex characters"
            ) from None
        if (
            len(decoded) != 32
            or base64.urlsafe_b64encode(decoded).decode("ascii") != raw
        ):
            raise ValueError(
                "Encryption key must be URL-safe Base64 encoding of 32 bytes or 64 hex characters"
            )
        return value


@lru_cache
def get_app_settings() -> AppSettings:
    return AppSettings()


@lru_cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()


@lru_cache
def get_encryption_settings() -> EncryptionSettings:
    return EncryptionSettings()

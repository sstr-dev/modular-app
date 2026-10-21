"""Shared configuration foundations and lazily loaded infrastructure settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = PROJECT_ROOT / ".env"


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

    @computed_field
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


@lru_cache
def get_app_settings() -> AppSettings:
    return AppSettings()


@lru_cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()

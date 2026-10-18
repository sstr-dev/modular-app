import warnings
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    EmailStr,
    HttpUrl,
    SecretStr,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# Go up three levels from config.py -> core -> app -> .env
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
ENV_PATH = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_ignore_empty=True,
        extra="ignore",
    )

    DEBUG: bool = False

    LOG_LEVEL: str = "INFO"
    UVICORN_ACCESS_LOG_LEVEL: str = "WARNING"
    SQLALCHEMY_LOG_LEVEL: str = "WARNING"
    ALEMBIC_LOG_LEVEL: str = "WARNING"
    SQLALCHEMY_ECHO: bool = False
    LOG_FORMAT: str = "json"

    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str
    # 60 minutes * 24 hours * 8 days = 8 days
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    FRONTEND_HOST: str = "http://localhost:5173"

    FASTAPI_ENV: Literal["development"] | None = None

    SERVE_FRONTEND: bool = False
    SERVE_FRONTEND_PATH: Path | None = None

    CORS_ORIGINS: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def all_cors_origins(self) -> list[str]:
        if self.CORS_ORIGINS == "*":
            return ["*"]
        elif self.CORS_ORIGINS:
            return [
                origin.strip()
                for origin in self.CORS_ORIGINS.split(",")
                if origin.strip()
            ]
            return [str(origin).rstrip("/") for origin in self.CORS_ORIGINS]
        return []

    PROJECT_NAME: str
    SENTRY_DSN: HttpUrl | None = None
    DATABASE_URL: str

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _use_async_driver(cls, value: str) -> str:
        try:
            url = make_url(str(value))
        except (ArgumentError, ValueError) as exc:
            raise ValueError("Invalid database URL") from exc
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
            url = url.set(drivername="postgresql+psycopg")
            if not url.host or not url.database:
                raise ValueError("PostgreSQL requires a host and database")
        elif url.drivername in {"sqlite", "sqlite+pysqlite", "sqlite+aiosqlite"}:
            url = url.set(drivername="sqlite+aiosqlite")
            if url.host or url.username or url.password or url.port:
                raise ValueError("SQLite requires a file path or :memory:")
        else:
            raise ValueError("Use PostgreSQL with psycopg or SQLite with aiosqlite")
        return url.render_as_string(hide_password=False)

    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    EMAILS_FROM_EMAIL: EmailStr | None = None
    EMAILS_FROM_NAME: str | None = None

    @model_validator(mode="after")
    def _set_default_emails_from(self) -> Self:
        if not self.EMAILS_FROM_NAME:
            self.EMAILS_FROM_NAME = self.PROJECT_NAME
        return self

    EMAIL_RESET_TOKEN_EXPIRE_HOURS: int = 48

    @computed_field  # type: ignore[prop-decorator]
    @property
    def emails_enabled(self) -> bool:
        return bool(self.SMTP_HOST and self.EMAILS_FROM_EMAIL)

    EMAIL_TEST_USER: EmailStr = "test@example.com"
    FIRST_SUPERUSER: EmailStr
    # FIRST_SUPERUSER_PASSWORD: SecretStr
    # FIRST_SUPERUSER_PASSWORD_FILE: str
    FIRST_SUPERUSER_PASSWORD: SecretStr | None = None
    FIRST_SUPERUSER_PASSWORD_FILE: Path | None = None
    FIRST_SUPERUSER_USERNAME: str = "admin"
    FIRST_SUPERUSER_DISPLAY_NAME: str = "Administrator"

    def _check_default_secret(self, var_name: str, value: str | None) -> None:
        if value == "changethis":
            message = (
                f'The value of {var_name} is "changethis", '
                "for security, please change it, at least for deployments."
            )
            if self.FASTAPI_ENV == "development":
                warnings.warn(message, stacklevel=1)
            else:
                raise ValueError(message)

    @model_validator(mode="after")
    def _enforce_non_default_secrets(self) -> Self:
        self._check_default_secret("SECRET_KEY", self.SECRET_KEY)
        url = make_url(self.DATABASE_URL)
        if url.get_backend_name() == "postgresql":
            self._check_default_secret("DATABASE_URL password", url.password)
        self._check_default_secret(
            "FIRST_SUPERUSER_PASSWORD",
            self.FIRST_SUPERUSER_PASSWORD.get_secret_value()
            if self.FIRST_SUPERUSER_PASSWORD
            else None,
        )

        return self


settings = Settings()  # type: ignore # ty: ignore[unused-ignore-comment]

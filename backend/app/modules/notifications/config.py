from functools import lru_cache

from pydantic import EmailStr, Field, SecretStr

from app.core.config import ModuleSettings


class NotificationSettings(ModuleSettings):
    PROJECT_NAME: str
    FRONTEND_HOST: str = "http://localhost:5173"
    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    EMAILS_FROM_EMAIL: EmailStr | None = None
    EMAILS_FROM_NAME: str | None = None


@lru_cache
def get_settings() -> NotificationSettings:
    return NotificationSettings()

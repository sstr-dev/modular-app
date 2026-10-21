from functools import lru_cache
from typing import Self

from pydantic import EmailStr, Field, SecretStr, model_validator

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

    @model_validator(mode="after")
    def default_sender(self) -> Self:
        if not self.EMAILS_FROM_NAME:
            self.EMAILS_FROM_NAME = self.PROJECT_NAME
        return self

    @property
    def emails_enabled(self) -> bool:
        return bool(self.SMTP_HOST and self.EMAILS_FROM_EMAIL)


@lru_cache
def get_settings() -> NotificationSettings:
    return NotificationSettings()

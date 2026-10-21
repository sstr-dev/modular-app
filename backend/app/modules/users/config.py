from functools import lru_cache
from pathlib import Path

from pydantic import EmailStr, Field, SecretStr, field_validator

from app.core.config import ModuleSettings

DOMAIN_LABEL = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
SERVICE_ACCOUNT_DOMAIN_PATTERN = rf"{DOMAIN_LABEL}(?:\.{DOMAIN_LABEL})*"


class UserSettings(ModuleSettings):
    SERVICE_ACCOUNT_DOMAIN: str = Field(
        default="service-account.localhost",
        max_length=239,
        pattern=rf"^{SERVICE_ACCOUNT_DOMAIN_PATTERN}$",
    )

    @field_validator("SERVICE_ACCOUNT_DOMAIN", mode="before")
    @classmethod
    def normalize_domain(cls, value: str) -> str:
        return value.strip().lower()


@lru_cache
def get_settings() -> UserSettings:
    return UserSettings()


class BootstrapSettings(ModuleSettings):
    """Settings required only by the initial-user command."""

    FIRST_SUPERUSER: EmailStr
    FIRST_SUPERUSER_PASSWORD: SecretStr | None = None
    FIRST_SUPERUSER_PASSWORD_FILE: Path | None = None
    FIRST_SUPERUSER_DISPLAY_NAME: str = "Administrator"


@lru_cache
def get_bootstrap_settings() -> BootstrapSettings:
    return BootstrapSettings()

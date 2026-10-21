from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings


class AuthSettings(ModuleSettings):
    SECRET_KEY: SecretStr
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60 * 24 * 8, gt=0)
    EMAIL_RESET_TOKEN_EXPIRE_HOURS: int = Field(default=48, gt=0)

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value() or value.get_secret_value() == "changethis":
            raise ValueError("Configure a non-default SECRET_KEY")
        return value


@lru_cache
def get_settings() -> AuthSettings:
    return AuthSettings()

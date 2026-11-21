from functools import lru_cache
from typing import Self

from pydantic import Field, HttpUrl, SecretStr, field_validator, model_validator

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


class OIDCBootstrapSettings(ModuleSettings):
    OIDC_SLUG: str = Field(
        default="default",
        min_length=1,
        max_length=100,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    OIDC_ENABLED: bool = False
    OIDC_DISCOVERY_URL: HttpUrl | None = Field(default=None, max_length=500)
    OIDC_ISSUER_URL: HttpUrl | None = None
    OIDC_CLIENT_ID: str | None = Field(default=None, min_length=1, max_length=255)
    OIDC_CLIENT_SECRET: SecretStr | None = None
    OIDC_SCOPES: str = Field(
        default="openid email profile", min_length=1, max_length=500
    )
    OIDC_BUTTON_TEXT: str = Field(
        default="Login with SSO", min_length=1, max_length=100
    )
    OIDC_AUTO_CREATE_USERS: bool = False
    OIDC_GROUPS_CLAIM: str = Field(default="groups", min_length=1, max_length=255)
    OIDC_GROUP_ROLE_MAPPING: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("OIDC_GROUP_ROLE_MAPPING")
    @classmethod
    def validate_mapping(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        for group, roles in value.items():
            if not group.strip() or any(
                not role.strip() or len(role) > 50 for role in roles
            ):
                raise ValueError(
                    "Group mapping requires non-empty groups and role keys up to 50 characters"
                )
        return value

    @model_validator(mode="after")
    def validate_provider(self) -> Self:
        if self.OIDC_ENABLED and (
            self.OIDC_ISSUER_URL is None or self.OIDC_CLIENT_ID is None
        ):
            raise ValueError("Enabled OIDC requires OIDC_ISSUER_URL and OIDC_CLIENT_ID")
        if self.OIDC_ISSUER_URL is not None and len(str(self.OIDC_ISSUER_URL)) > 500:
            raise ValueError("OIDC_ISSUER_URL exceeds 500 characters")
        return self

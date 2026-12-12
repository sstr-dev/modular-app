import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    field_validator,
)

from app.core.schemas import Schema
from app.modules.rbac.schemas import RolePublic
from app.modules.users.config import SERVICE_ACCOUNT_DOMAIN_PATTERN


class UserBase(Schema):
    is_service_account: bool = False
    email: EmailStr = Field(max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)
    password_login_enabled: bool = True


class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)
    role_ids: list[Annotated[int, Field(strict=True, gt=0)]] = Field(
        default_factory=list, description="IDs of roles assigned to the new user."
    )


class UserRegister(Schema):
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


class UserUpdate(Schema):
    email: EmailStr | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None
    full_name: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserRolesUpdate(Schema):
    """Replace role assignments without changing user account attributes."""

    model_config = ConfigDict(extra="forbid")
    role_ids: list[Annotated[int, Field(strict=True, gt=0)]]


class UserPermissionsUpdate(Schema):
    """Replace direct permissions without changing role assignments."""

    model_config = ConfigDict(extra="forbid")
    permission_ids: list[Annotated[int, Field(strict=True, gt=0)]]


class UserUpdateMe(Schema):
    full_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)


class Appearance(Schema):
    """How the UI looks for one user; the frontend applies it on every device."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["light", "dark", "system"] = Field(
        default="system", description="Colour mode; system follows the device."
    )
    accent: Literal["teal", "blue", "violet", "rose", "orange", "green"] = Field(
        default="teal", description="Colour of buttons, links and highlights."
    )
    base: Literal["neutral", "slate", "stone", "zinc"] = Field(
        default="neutral", description="Tint of backgrounds, borders and grey text."
    )
    radius: Literal["none", "small", "default", "large"] = Field(
        default="default", description="Corner rounding of controls and cards."
    )


class UpdatePassword(Schema):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserPublic(UserBase):
    id: uuid.UUID
    last_login_at: datetime | None = None
    created_at: datetime | None = None

    @field_validator("email", mode="wrap")
    @classmethod
    def validate_public_email(
        cls, value: Any, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
    ) -> str:
        """Allow internal generated addresses only for service-account responses."""
        if (
            info.data.get("is_service_account")
            and isinstance(value, str)
            and len(value) <= 255
            and re.fullmatch(
                rf"apikey-[0-9a-f]{{8}}@{SERVICE_ACCOUNT_DOMAIN_PATTERN}", value
            )
        ):
            return value
        validated: str = handler(value)
        return validated


class UserMePublic(UserPublic):
    """Current user with assigned permission keys."""

    permissions: list[str] = Field(
        description="Union of role and direct permission keys."
    )
    appearance: Appearance | None = Field(
        default=None, description="Saved UI appearance; null if never saved."
    )

    @field_validator("appearance", mode="wrap")
    @classmethod
    def drop_unknown_appearance(
        cls, value: Any, handler: ValidatorFunctionWrapHandler
    ) -> Appearance | None:
        """Ignore a stored appearance with values this version no longer offers."""
        try:
            result: Appearance | None = handler(value)
        except ValidationError:
            return None
        return result


class OIDCRolePublic(RolePublic):
    provider_id: int
    provider_slug: str
    provider_enabled: bool


class UserWithRolesPublic(UserPublic):
    """Administrative user-list entry with explicitly loaded role assignments."""

    roles: list[RolePublic]
    oidc_roles: list[OIDCRolePublic] = Field(default_factory=list)


class UsersPublic(Schema):
    data: list[UserWithRolesPublic]
    count: int

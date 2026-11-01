import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import EmailStr
from sqlalchemy import Column, DateTime
from sqlmodel import Field, Relationship

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel
from app.modules.rbac.models import UserPermission, UserRole

if TYPE_CHECKING:
    from app.modules.api_keys.models import ApiKey
    from app.modules.auth.models import OAuthIdentity, UserSession
    from app.modules.items.models import Item
    from app.modules.rbac.models import Permission, Role


class User(ORMModel, table=True):
    email: EmailStr = Field(unique=True, index=True, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    full_name: str | None = Field(default=None, max_length=255)
    password_login_enabled: bool = True
    is_service_account: bool = False
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    hashed_password: str | None = Field(default=None)
    last_login_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime | None = Field(default_factory=get_datetime_utc)
    oauth_identities: list[OAuthIdentity] = Relationship(
        back_populates="user", cascade_delete=True
    )
    sessions: list[UserSession] = Relationship(
        back_populates="user", cascade_delete=True
    )
    items: list[Item] = Relationship(back_populates="owner", cascade_delete=True)
    api_keys: list[ApiKey] = Relationship(back_populates="user")
    roles: list[Role] = Relationship(back_populates="users", link_model=UserRole)
    direct_permissions: list[Permission] = Relationship(
        back_populates="users", link_model=UserPermission
    )

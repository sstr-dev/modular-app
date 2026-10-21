import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Text
from sqlmodel import Field, Relationship

from app.core.models import ORMModel

if TYPE_CHECKING:
    from app.modules.users.models import User


class UserRole(ORMModel, table=True):
    __tablename__ = "user_roles"
    user_id: uuid.UUID = Field(
        foreign_key="user.id", ondelete="CASCADE", primary_key=True
    )
    role_id: int = Field(foreign_key="roles.id", ondelete="CASCADE", primary_key=True)


class RolePermission(ORMModel, table=True):
    __tablename__ = "role_permissions"
    role_id: int = Field(foreign_key="roles.id", ondelete="CASCADE", primary_key=True)
    permission_id: int = Field(
        foreign_key="permissions.id", ondelete="CASCADE", primary_key=True
    )


class UserPermission(ORMModel, table=True):
    __tablename__ = "user_permissions"
    user_id: uuid.UUID = Field(
        foreign_key="user.id", ondelete="CASCADE", primary_key=True
    )
    permission_id: int = Field(
        foreign_key="permissions.id", ondelete="CASCADE", primary_key=True
    )


class Role(ORMModel, table=True):
    key: str = Field(max_length=50, unique=True)
    name: str = Field(max_length=100)
    description: str | None = Field(default=None, sa_type=Text)
    __tablename__ = "roles"
    id: int | None = Field(default=None, primary_key=True)
    is_system: bool = False
    users: list[User] = Relationship(back_populates="roles", link_model=UserRole)
    permissions: list[Permission] = Relationship(
        back_populates="roles", link_model=RolePermission
    )


class Permission(ORMModel, table=True):
    key: str = Field(max_length=100, unique=True)
    description: str | None = Field(default=None, sa_type=Text)
    category: str | None = Field(default=None, max_length=50)
    __tablename__ = "permissions"
    id: int | None = Field(default=None, primary_key=True)
    is_system: bool = False
    roles: list[Role] = Relationship(
        back_populates="permissions", link_model=RolePermission
    )
    users: list[User] = Relationship(
        back_populates="direct_permissions", link_model=UserPermission
    )

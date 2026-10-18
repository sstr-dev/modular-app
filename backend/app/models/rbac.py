import uuid
from typing import TYPE_CHECKING

from pydantic import ConfigDict
from sqlalchemy import Text
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from .user import User


class UserRole(SQLModel, table=True):
    __tablename__ = "user_roles"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", ondelete="CASCADE", primary_key=True
    )
    role_id: int = Field(
        foreign_key="roles.id", ondelete="CASCADE", primary_key=True
    )


class RolePermission(SQLModel, table=True):
    __tablename__ = "role_permissions"

    role_id: int = Field(
        foreign_key="roles.id", ondelete="CASCADE", primary_key=True
    )
    permission_id: int = Field(
        foreign_key="permissions.id", ondelete="CASCADE", primary_key=True
    )


class UserPermission(SQLModel, table=True):
    __tablename__ = "user_permissions"

    user_id: uuid.UUID = Field(
        foreign_key="user.id", ondelete="CASCADE", primary_key=True
    )
    permission_id: int = Field(
        foreign_key="permissions.id", ondelete="CASCADE", primary_key=True
    )


class RoleBase(SQLModel):
    """Role attributes shared by request and response models."""

    key: str = Field(max_length=50, unique=True)
    name: str = Field(max_length=100)
    description: str | None = Field(default=None, sa_type=Text)


class RoleCreate(RoleBase):
    """Create a non-system role. The is_system field cannot be supplied."""

    model_config = ConfigDict(extra="forbid")


class RoleUpdate(SQLModel):
    """Update supplied role attributes only. The is_system field is read-only."""

    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None


class Role(RoleBase, table=True):
    __tablename__ = "roles"

    id: int | None = Field(default=None, primary_key=True)
    is_system: bool = False

    users: list[User] = Relationship(back_populates="roles", link_model=UserRole)
    permissions: list[Permission] = Relationship(
        back_populates="roles", link_model=RolePermission
    )


class RolePublic(RoleBase):
    """Public role attributes without user or permission assignments."""

    id: int
    is_system: bool = Field(default=False, description="Whether this is a system role. Read-only through the API.")


class RolesPublic(SQLModel):
    """A page of roles and the total number of available roles."""

    data: list[RolePublic]
    count: int


class PermissionBase(SQLModel):
    """Permission attributes shared by request and response models."""

    key: str = Field(max_length=100, unique=True)
    description: str | None = Field(default=None, sa_type=Text)
    category: str | None = Field(default=None, max_length=50)


class PermissionCreate(PermissionBase):
    """Create a non-system permission. The is_system field cannot be supplied."""

    model_config = ConfigDict(extra="forbid")


class PermissionUpdate(SQLModel):
    """Update supplied permission attributes only. The is_system field is read-only."""

    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(default=None, max_length=100)
    description: str | None = None
    category: str | None = Field(default=None, max_length=50)


class Permission(PermissionBase, table=True):
    __tablename__ = "permissions"

    id: int | None = Field(default=None, primary_key=True)
    is_system: bool = False

    roles: list[Role] = Relationship(
        back_populates="permissions", link_model=RolePermission
    )
    users: list[User] = Relationship(
        back_populates="direct_permissions", link_model=UserPermission
    )


class PermissionPublic(PermissionBase):
    """Public permission attributes without user or role assignments."""

    id: int
    is_system: bool = Field(default=False, description="Whether this is a system permission. Read-only through the API.")


class PermissionsPublic(SQLModel):
    """A page of permissions and the total number of available permissions."""

    data: list[PermissionPublic]
    count: int

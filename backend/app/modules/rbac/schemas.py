from typing import Annotated

from pydantic import ConfigDict, Field

from app.core.schemas import Schema


class RoleBase(Schema):
    """Role attributes shared by request and response models."""

    key: str = Field(max_length=50)
    name: str = Field(max_length=100)
    description: str | None = Field(default=None)


class RoleCreate(RoleBase):
    """Create a non-system role. The is_system field cannot be supplied."""

    model_config = ConfigDict(extra="forbid")


class RoleUpdate(Schema):
    """Update supplied role attributes only. The is_system field is read-only."""

    model_config = ConfigDict(extra="forbid")
    key: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=100)
    description: str | None = None


class RolePermissionsUpdate(Schema):
    """Replace a role's permission assignments with the supplied IDs."""

    model_config = ConfigDict(extra="forbid")
    permission_ids: list[Annotated[int, Field(strict=True, gt=0)]]


class RolePublic(RoleBase):
    """Public role attributes without user or permission assignments."""

    id: int
    is_system: bool = Field(
        default=False,
        description="Whether this is a system role. Read-only through the API.",
    )


class RolesPublic(Schema):
    """A page of roles and the total number of available roles."""

    data: list[RolePublic]
    count: int


class PermissionBase(Schema):
    """Permission attributes shared by request and response models."""

    key: str = Field(max_length=100)
    description: str | None = Field(default=None)
    category: str | None = Field(default=None, max_length=50)


class PermissionCreate(PermissionBase):
    """Create a non-system permission. The is_system field cannot be supplied."""

    model_config = ConfigDict(extra="forbid")


class PermissionUpdate(Schema):
    """Update supplied permission attributes only. The is_system field is read-only."""

    model_config = ConfigDict(extra="forbid")
    key: str | None = Field(default=None, max_length=100)
    description: str | None = None
    category: str | None = Field(default=None, max_length=50)


class PermissionPublic(PermissionBase):
    """Public permission attributes without user or role assignments."""

    id: int
    is_system: bool = Field(
        default=False,
        description="Whether this is a system permission. Read-only through the API.",
    )


class PermissionsPublic(Schema):
    """A page of permissions and the total number of available permissions."""

    data: list[PermissionPublic]
    count: int

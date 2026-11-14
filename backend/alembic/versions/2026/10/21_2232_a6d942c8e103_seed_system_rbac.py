"""Seed system roles, permissions, and their assignments.

Revision ID: a6d942c8e103
Revises: fb3b9b9ef19a
"""

from alembic import op
import sqlalchemy as sa

revision = "a6d942c8e103"
down_revision = "fb3b9b9ef19a"
branch_labels = None
depends_on = None

ROLES = [
    {"key": "viewer", "name": "Viewer", "description": "Read-only access"},
    {
        "key": "user",
        "name": "User",
        "description": "Standard user with read/write access",
    },
    {
        "key": "admin",
        "name": "Administrator",
        "description": "Full access administrator",
    },
]

PERMISSIONS = [
    {"key": "items:read_own", "description": "Read own items", "category": "items"},
    {"key": "items:create_own", "description": "Create own items", "category": "items"},
    {"key": "items:update_own", "description": "Update own items", "category": "items"},
    {"key": "items:delete_own", "description": "Delete own items", "category": "items"},
    {"key": "items:manage", "description": "Manage all items", "category": "items"},
    {
        "key": "user_api_keys:read_own",
        "description": "View own API keys",
        "category": "user_api_keys",
    },
    {
        "key": "user_api_keys:create_own",
        "description": "Create own API keys",
        "category": "user_api_keys",
    },
    {
        "key": "user_api_keys:delete_own",
        "description": "Delete own API keys",
        "category": "user_api_keys",
    },
    {
        "key": "admin:users_manage",
        "description": "Manage users (admin)",
        "category": "admin",
    },
    {
        "key": "admin:rbac_manage",
        "description": "Manage roles and permissions (admin)",
        "category": "admin",
    },
    {
        "key": "admin:devices_manage",
        "description": "Manage devices (admin)",
        "category": "admin",
    },
    {
        "key": "admin:plugins_manage",
        "description": "Manage plugins (admin)",
        "category": "admin",
    },
    {
        "key": "admin:system",
        "description": "Manage system configuration (admin)",
        "category": "admin",
    },
    {
        "key": "api_keys:manage",
        "description": "Manage all API keys",
        "category": "api_keys",
    },
    {"key": "audit:read", "description": "Read audit logs (admin)", "category": "admin"},
]

ROLE_PERMISSIONS = {
    "viewer": ["items:read_own"],
    "user": [
        "items:read_own",
        "items:create_own",
        "items:update_own",
        "items:delete_own",
        "user_api_keys:read_own",
        "user_api_keys:create_own",
        "user_api_keys:delete_own",
    ],
    "admin": [permission["key"] for permission in PERMISSIONS],
}

# Keep migrations independent of application models and future permission changes.
roles = sa.table(
    "roles",
    sa.column("id", sa.Integer()),
    sa.column("key", sa.String(50)),
    sa.column("name", sa.String(100)),
    sa.column("description", sa.Text()),
    sa.column("is_system", sa.Boolean()),
)
permissions = sa.table(
    "permissions",
    sa.column("id", sa.Integer()),
    sa.column("key", sa.String(100)),
    sa.column("description", sa.Text()),
    sa.column("category", sa.String(50)),
    sa.column("is_system", sa.Boolean()),
)
role_permissions = sa.table(
    "role_permissions",
    sa.column("role_id", sa.Integer()),
    sa.column("permission_id", sa.Integer()),
)


def upgrade() -> None:
    # Key collisions deliberately fail rather than altering existing custom roles.
    op.bulk_insert(roles, [{**role, "is_system": True} for role in ROLES])
    op.bulk_insert(
        permissions,
        [{**permission, "is_system": True} for permission in PERMISSIONS],
    )
    for role_key, permission_keys in ROLE_PERMISSIONS.items():
        op.execute(
            role_permissions.insert().from_select(
                ["role_id", "permission_id"],
                sa.select(roles.c.id, permissions.c.id)
                .select_from(roles.join(permissions, sa.true()))
                .where(
                    roles.c.key == role_key,
                    permissions.c.key.in_(permission_keys),
                ),
            )
        )


def downgrade() -> None:
    # Foreign-key cascades remove assignments, preserving users and custom records.
    op.execute(
        roles.delete().where(
            roles.c.key.in_([role["key"] for role in ROLES]),
            roles.c.is_system.is_(True),
        )
    )
    op.execute(
        permissions.delete().where(
            permissions.c.key.in_([permission["key"] for permission in PERMISSIONS]),
            permissions.c.is_system.is_(True),
        )
    )

"""Add printer overview and detail permissions."""

import sqlalchemy as sa

from alembic import op

revision = "b72e4c901a36"
down_revision = "df218de573da"
branch_labels = None
depends_on = None

permissions = sa.table(
    "permissions",
    sa.column("id", sa.Integer()),
    sa.column("key", sa.String()),
    sa.column("description", sa.Text()),
    sa.column("category", sa.String()),
    sa.column("is_system", sa.Boolean()),
)
roles = sa.table("roles", sa.column("id", sa.Integer()), sa.column("key", sa.String()))
role_permissions = sa.table(
    "role_permissions",
    sa.column("role_id", sa.Integer()),
    sa.column("permission_id", sa.Integer()),
)
KEYS = ["printers:read", "printers:details"]


def upgrade() -> None:
    op.bulk_insert(
        permissions,
        [
            {
                "key": key,
                "description": description,
                "category": "printers",
                "is_system": True,
            }
            for key, description in zip(
                KEYS,
                [
                    "View printers and their current status",
                    "View printer details (also requires printers:read)",
                ],
                strict=True,
            )
        ],
    )
    for role, keys in {"viewer": KEYS[:1], "user": KEYS, "admin": KEYS}.items():
        op.execute(
            role_permissions.insert().from_select(
                ["role_id", "permission_id"],
                sa.select(roles.c.id, permissions.c.id)
                .select_from(roles.join(permissions, sa.true()))
                .where(roles.c.key == role, permissions.c.key.in_(keys)),
            )
        )


def downgrade() -> None:
    ids = sa.select(permissions.c.id).where(permissions.c.key.in_(KEYS))
    for table_name in ("role_permissions", "user_permissions"):
        links = sa.table(table_name, sa.column("permission_id", sa.Integer()))
        op.execute(links.delete().where(links.c.permission_id.in_(ids)))
    op.execute(permissions.delete().where(permissions.c.key.in_(KEYS)))

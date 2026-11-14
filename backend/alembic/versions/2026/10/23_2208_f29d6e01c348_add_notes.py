"""Add private/shared notes and their permissions."""

import sqlalchemy as sa

from alembic import op

revision = "f29d6e01c348"
down_revision = "e18c5d90b237"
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
KEYS = ["notes:read", "notes:write", "notes:delete"]


def upgrade() -> None:
    op.create_table(
        "notes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("is_shared", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    for name in ("owner_id", "is_shared", "updated_at"):
        op.create_index(f"ix_notes_{name}", "notes", [name])
    op.bulk_insert(
        permissions,
        [
            {
                "key": "notes:read",
                "description": "Read own private and shared notes",
                "category": "notes",
                "is_system": True,
            },
            {
                "key": "notes:write",
                "description": "Create notes and edit own or shared notes",
                "category": "notes",
                "is_system": True,
            },
            {
                "key": "notes:delete",
                "description": "Delete own notes",
                "category": "notes",
                "is_system": True,
            },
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
    op.drop_table("notes")

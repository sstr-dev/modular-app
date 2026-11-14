"""Remove the FastAPI template Items feature and its permissions."""

import sqlalchemy as sa

from alembic import op

revision = "b7c4e2a91d05"
down_revision = "e61b3f890d25"
branch_labels = None
depends_on = None

ITEM_PERMISSIONS = (
    ("items:read_own", "Read own items"),
    ("items:create_own", "Create own items"),
    ("items:update_own", "Update own items"),
    ("items:delete_own", "Delete own items"),
    ("items:manage", "Manage all items"),
)
ROLE_PERMISSIONS = {
    "viewer": ["items:read_own"],
    "user": [
        "items:read_own",
        "items:create_own",
        "items:update_own",
        "items:delete_own",
    ],
}

roles = sa.table("roles", sa.column("id", sa.Integer()), sa.column("key", sa.String()))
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
user_permissions = sa.table(
    "user_permissions", sa.column("permission_id", sa.Integer())
)


def upgrade():
    item_ids = sa.select(permissions.c.id).where(permissions.c.key.like("items:%"))
    # Explicit deletes: SQLite may run without foreign-key cascades.
    op.execute(
        role_permissions.delete().where(role_permissions.c.permission_id.in_(item_ids))
    )
    op.execute(
        user_permissions.delete().where(user_permissions.c.permission_id.in_(item_ids))
    )
    op.execute(permissions.delete().where(permissions.c.key.like("items:%")))
    op.drop_table("item")


def downgrade():
    op.create_table(
        "item",
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["user.id"], name="item_owner_id_fkey", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.bulk_insert(
        permissions,
        [
            {
                "key": key,
                "description": description,
                "category": "items",
                "is_system": True,
            }
            for key, description in ITEM_PERMISSIONS
        ],
    )
    for role_key, keys in ROLE_PERMISSIONS.items():
        op.execute(
            role_permissions.insert().from_select(
                ["role_id", "permission_id"],
                sa.select(roles.c.id, permissions.c.id)
                .select_from(roles.join(permissions, sa.true()))
                .where(roles.c.key == role_key, permissions.c.key.in_(keys)),
            )
        )

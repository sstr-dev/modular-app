"""Add OIDC settings, group mapping, authorization state and permissions.

Revision ID: c83f5d012b47
Revises: b72e4c901a36
"""

import sqlalchemy as sa

from alembic import op

revision = "c83f5d012b47"
down_revision = "b72e4c901a36"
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
KEYS = ["oidc:read", "oidc:write"]


def upgrade():
    op.create_table(
        "oidc_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("issuer_url", sa.String(500), nullable=True),
        sa.Column("client_id", sa.String(255), nullable=True),
        sa.Column("client_secret_enc", sa.Text(), nullable=True),
        sa.Column("scopes", sa.String(500), nullable=False),
        sa.Column("button_text", sa.String(100), nullable=False),
        sa.Column("auto_create_users", sa.Boolean(), nullable=False),
        sa.Column("groups_claim", sa.String(255), nullable=False),
        sa.Column("group_role_mapping", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_oidc_settings_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "oidc_auth_states",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("code_verifier", sa.String(128), nullable=False),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("redirect_uri", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_oidc_auth_states_state", "oidc_auth_states", ["state"], unique=True
    )

    op.bulk_insert(
        permissions,
        [
            {
                "key": key,
                "description": description,
                "category": "oidc",
                "is_system": True,
            }
            for key, description in zip(
                KEYS,
                [
                    "View OIDC settings without secrets",
                    "Manage OIDC settings and group mappings",
                ],
                strict=True,
            )
        ],
    )
    op.execute(
        role_permissions.insert().from_select(
            ["role_id", "permission_id"],
            sa.select(roles.c.id, permissions.c.id)
            .select_from(roles.join(permissions, sa.true()))
            .where(roles.c.key == "admin", permissions.c.key.in_(KEYS)),
        )
    )


def downgrade():
    ids = sa.select(permissions.c.id).where(permissions.c.key.in_(KEYS))
    for table_name in ("role_permissions", "user_permissions"):
        links = sa.table(table_name, sa.column("permission_id", sa.Integer()))
        op.execute(links.delete().where(links.c.permission_id.in_(ids)))
    op.execute(permissions.delete().where(permissions.c.key.in_(KEYS)))
    op.drop_index("ix_oidc_auth_states_state", table_name="oidc_auth_states")
    op.drop_table("oidc_auth_states")
    op.drop_table("oidc_settings")

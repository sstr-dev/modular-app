"""Add users, roles and revocable credentials without default passwords."""

import sqlalchemy as sa
from alembic import op

revision = "0013_auth"
down_revision = "0012_navigation_defaults"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_control",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
    )
    op.bulk_insert(
        sa.table("auth_control", sa.column("id"), sa.column("version")), [{"id": 1, "version": 0}]
    )
    op.create_table(
        "auth_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(100), nullable=False, unique=True),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.Column("failed_attempts", sa.Integer, nullable=False),
        sa.Column("locked_until", sa.Integer, nullable=False),
    )
    op.create_table(
        "auth_roles",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("permissions", sa.JSON, nullable=False),
    )
    op.create_table(
        "auth_user_roles",
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "role_key",
            sa.String(80),
            sa.ForeignKey("auth_roles.key", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_table(
        "auth_credentials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON, nullable=False),
        sa.Column("expires_at", sa.Integer, nullable=False),
    )
    op.create_index("ix_auth_credentials_user_id", "auth_credentials", ["user_id"])


def downgrade() -> None:
    for table in (
        "auth_credentials",
        "auth_user_roles",
        "auth_roles",
        "auth_users",
        "auth_control",
    ):
        op.drop_table(table)

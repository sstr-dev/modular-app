"""Add typed singleton application settings."""

import sqlalchemy as sa

from alembic import op

revision = "c49f1d678b03"
down_revision = "b38e0c567a92"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "app_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("app_name", sa.String(100), nullable=False),
        sa.Column("public_url", sa.String(500), nullable=True),
        sa.Column("default_language", sa.String(35), nullable=False),
        sa.Column("default_timezone", sa.String(100), nullable=False),
        sa.Column("registration_enabled", sa.Boolean(), nullable=False),
        sa.Column("auth_mode", sa.String(16), nullable=False),
        sa.Column("password_login_enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_app_settings_singleton"),
        sa.CheckConstraint(
            "auth_mode IN ('required', 'optional', 'disabled')",
            name="ck_app_settings_auth_mode",
        ),
    )


def downgrade():
    op.drop_table("app_settings")

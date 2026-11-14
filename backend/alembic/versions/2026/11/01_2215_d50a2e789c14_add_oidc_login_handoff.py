"""Add browser-bound OIDC handoffs and provider-owned role grants."""

import sqlalchemy as sa

from alembic import op

revision = "d50a2e789c14"
down_revision = "c49f1d678b03"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "oidc_login_ticket",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column("browser_hash", sa.String(64), nullable=False),
        sa.Column(
            "provider_id",
            sa.Integer(),
            sa.ForeignKey("oidc_settings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "identity_id",
            sa.Uuid(),
            sa.ForeignKey("oauth_identity.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_oidc_login_ticket_expires_at", "oidc_login_ticket", ["expires_at"]
    )
    op.create_table(
        "oidc_role_grant",
        sa.Column(
            "provider_id",
            sa.Integer(),
            sa.ForeignKey("oidc_settings.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "role_id",
            sa.Integer(),
            sa.ForeignKey("roles.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )


def downgrade():
    op.drop_table("oidc_role_grant")
    op.drop_index("ix_oidc_login_ticket_expires_at", table_name="oidc_login_ticket")
    op.drop_table("oidc_login_ticket")

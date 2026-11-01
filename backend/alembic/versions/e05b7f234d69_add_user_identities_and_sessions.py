"""Add external identities, revocable sessions and login timestamps.

Revision ID: e05b7f234d69
Revises: c83f5d012b47
"""

import sqlalchemy as sa

from alembic import op

revision = "e05b7f234d69"
down_revision = "c83f5d012b47"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("user") as batch:
        batch.alter_column("hashed_password", existing_type=sa.String(), nullable=True)
        batch.add_column(
            sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True)
        )
    op.create_table(
        "oauth_identity",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("issuer", sa.String(500), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("provider_email", sa.String(255), nullable=True),
        sa.Column("provider_email_verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "issuer", "subject", name="uq_oauth_identity_issuer_subject"
        ),
    )
    op.create_index("ix_oauth_identity_user_id", "oauth_identity", ["user_id"])
    op.create_table(
        "user_session",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "oauth_identity_id",
            sa.Uuid(),
            sa.ForeignKey("oauth_identity.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
        sa.Column("ip_address", sa.String(50), nullable=True),
        sa.Column("name", sa.String(100), nullable=True),
    )
    for name in ("user_id", "oauth_identity_id", "expires_at"):
        op.create_index(f"ix_user_session_{name}", "user_session", [name])


def downgrade():
    op.drop_table("user_session")
    op.drop_table("oauth_identity")
    op.execute(
        sa.text(
            "UPDATE \"user\" SET hashed_password = '', password_login_enabled = false WHERE hashed_password IS NULL"
        )
    )
    with op.batch_alter_table("user") as batch:
        batch.drop_column("last_login_at")
        batch.alter_column("hashed_password", existing_type=sa.String(), nullable=False)

"""Add agent identities, configuration and bidirectional message storage."""

import sqlalchemy as sa
from alembic import op

revision = "a81d03c62f94"
down_revision = "e74cbd56a893"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column(
            "agent_type", sa.String(64), nullable=False, server_default="generic"
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("enrollment_hash", sa.String(64)),
        sa.Column("enrollment_expires_at", sa.DateTime(timezone=True)),
        sa.Column("credential_hash", sa.String(64)),
        sa.Column("access_hash", sa.String(64)),
        sa.Column("access_expires_at", sa.DateTime(timezone=True)),
        sa.Column("session_id", sa.Uuid()),
        sa.Column("config_revision", sa.Integer(), nullable=False),
        sa.Column("applied_revision", sa.Integer(), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("config_error", sa.Text()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "agent_transmission",
        sa.Column(
            "agent_id",
            sa.Uuid(),
            sa.ForeignKey("agent.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("topic", sa.String(128), nullable=False),
        sa.Column("device_id", sa.Uuid()),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_agent_transmission_created_at", "agent_transmission", ["created_at"]
    )


def downgrade() -> None:
    op.drop_table("agent_transmission")
    op.drop_table("agent")

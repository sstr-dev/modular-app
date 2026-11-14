"""Drop the unused agent_transmission table; agent traffic lives in Redis."""

import sqlalchemy as sa

from alembic import op

revision = "d4b9e3f1a702"
down_revision = "c1f4a8e27d36"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_agent_transmission_created_at", table_name="agent_transmission")
    op.drop_table("agent_transmission")


def downgrade() -> None:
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

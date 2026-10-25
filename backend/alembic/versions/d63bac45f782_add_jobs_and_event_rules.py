"""Add general jobs and event rules."""

import sqlalchemy as sa

from alembic import op

revision = "d63bac45f782"
down_revision = "c52a9b34f671"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("handler", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("actor", sa.String(200)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float()),
        sa.Column("finished_at", sa.Float()),
        sa.Column("retry_at", sa.Float()),
        sa.Column("error", sa.String(2000)),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'retrying', 'succeeded', 'failed')",
            name="ck_jobs_status",
        ),
    )
    op.create_index("ix_jobs_status", "jobs", ["status"])
    op.create_table(
        "event_rules",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("event", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("handler", sa.String(100), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
    )
    op.create_index("ix_event_rules_event", "event_rules", ["event"])


def downgrade() -> None:
    op.drop_index("ix_event_rules_event", table_name="event_rules")
    op.drop_table("event_rules")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_table("jobs")

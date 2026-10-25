"""Add recurring job schedules and handler results."""

import sqlalchemy as sa

from alembic import op

revision = "e74cbd56a893"
down_revision = "d63bac45f782"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("schedule_id", sa.String(32), nullable=True))
    op.add_column("jobs", sa.Column("result", sa.JSON(), nullable=True))
    op.create_index("ix_jobs_schedule_id", "jobs", ["schedule_id"])
    op.create_table(
        "job_schedules",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("handler", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("next_run_at", sa.Float(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("last_job_id", sa.String(32), nullable=True),
        sa.CheckConstraint("interval_seconds >= 60", name="ck_schedule_interval"),
    )
    op.create_index("ix_job_schedules_next_run_at", "job_schedules", ["next_run_at"])


def downgrade() -> None:
    op.drop_index("ix_job_schedules_next_run_at", table_name="job_schedules")
    op.drop_table("job_schedules")
    op.drop_index("ix_jobs_schedule_id", table_name="jobs")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("result")
        batch.drop_column("schedule_id")

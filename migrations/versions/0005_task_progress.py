"""Add optional percentage progress to SQL task tracking."""

import sqlalchemy as sa
from alembic import op

revision: str = "0005_task_progress"
down_revision: str | None = "0004_worker_records"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Keep historical and non-reporting tasks without a percentage."""
    op.add_column("task_records", sa.Column("progress", sa.Integer(), nullable=True))


def downgrade() -> None:
    """Remove percentage tracking without dropping task history."""
    with op.batch_alter_table("task_records") as batch:
        batch.drop_column("progress")

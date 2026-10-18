"""Persist the worker instance which actually claims each task.

Revision ID: 0003_task_worker
Revises: 0002_task_payload
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0003_task_worker"
down_revision: str | None = "0002_task_payload"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Keep pending and historical tasks unassigned until a worker claims them."""
    op.add_column("task_records", sa.Column("worker_id", sa.Uuid(), nullable=True))
    op.add_column("task_records", sa.Column("worker_name", sa.String(255), nullable=True))


def downgrade() -> None:
    """Remove worker attribution without deleting the original task history."""
    with op.batch_alter_table("task_records") as batch:
        batch.drop_column("worker_name")
        batch.drop_column("worker_id")

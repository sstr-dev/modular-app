"""Retain task inputs for safe retries; existing tasks keep an unknown input.

Revision ID: 0002_task_payload
Revises: 0001_task_records
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002_task_payload"
down_revision: str | None = "0001_task_records"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add nullable input so legacy records are preserved without invented data."""
    op.add_column("task_records", sa.Column("payload", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Remove retained inputs; task history itself remains intact."""
    with op.batch_alter_table("task_records") as batch:
        batch.drop_column("payload")

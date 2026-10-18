"""Create durable task records.

Revision ID: 0001_task_records
Revises: None
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0001_task_records"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Initialize a portable schema using generic UUID, JSON and timestamp types."""
    op.create_table(
        "task_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("celery_task_id", sa.String(36), nullable=False),
        sa.Column("task_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_task_records"),
        sa.UniqueConstraint("celery_task_id", name="uq_task_records_celery_task_id"),
    )
    op.create_index("ix_task_records_status", "task_records", ["status"])


def downgrade() -> None:
    """Remove task history; this operation intentionally destroys stored records."""
    op.drop_index("ix_task_records_status", table_name="task_records")
    op.drop_table("task_records")

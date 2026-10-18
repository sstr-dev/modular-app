"""Store optional durable worker metadata snapshots.

Revision ID: 0004_worker_records
Revises: 0003_task_worker
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0004_worker_records"
down_revision: str | None = "0003_task_worker"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create storage without enabling worker metadata writes."""
    op.create_table(
        "worker_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_worker_records"),
    )
    op.create_index("ix_worker_records_last_seen", "worker_records", ["last_seen"])


def downgrade() -> None:
    """Remove archived worker snapshots, leaving task history intact."""
    op.drop_index("ix_worker_records_last_seen", table_name="worker_records")
    op.drop_table("worker_records")

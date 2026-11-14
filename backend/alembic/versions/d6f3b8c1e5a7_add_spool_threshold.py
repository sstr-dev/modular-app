"""Low-stock threshold per inventory spool.

Revision ID: d6f3b8c1e5a7
Revises: c5e2a7b9d4f6
Create Date: 2026-11-14 23:00:00
"""

import sqlalchemy as sa

from alembic import op

revision = "d6f3b8c1e5a7"
down_revision = "c5e2a7b9d4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spool_threshold",
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("spool_id", sa.Integer(), nullable=False),
        sa.Column("low_stock_g", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("provider", "spool_id"),
    )


def downgrade() -> None:
    op.drop_table("spool_threshold")

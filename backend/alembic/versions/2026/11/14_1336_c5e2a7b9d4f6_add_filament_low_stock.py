"""Low-stock threshold per filament material.

Revision ID: c5e2a7b9d4f6
Revises: b4d1f6a8c3e5
Create Date: 2026-11-14 13:36:00
"""

import sqlalchemy as sa

from alembic import op

revision = "c5e2a7b9d4f6"
down_revision = "b4d1f6a8c3e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("filament_type", schema=None) as batch_op:
        batch_op.add_column(sa.Column("low_stock_g", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("filament_type", schema=None) as batch_op:
        batch_op.drop_column("low_stock_g")

"""Module settings edited in the UI (one JSON row per module section).

Revision ID: a3c9e5f7b2d4
Revises: f2a8c4d6b1e3
Create Date: 2026-11-14 13:01:00
"""

import sqlalchemy as sa

from alembic import op

revision = "a3c9e5f7b2d4"
down_revision = "f2a8c4d6b1e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "module_settings",
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("secrets", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint("module"),
    )


def downgrade() -> None:
    op.drop_table("module_settings")

"""Filament profile of a printer's tool 0 (other tools: tool_slots JSON).

Revision ID: f8b5d1e3a7c9
Revises: e7a4c9d2f6b8
Create Date: 2026-11-14 18:15:00
"""

import sqlalchemy as sa

from alembic import op

revision = "f8b5d1e3a7c9"
down_revision = "e7a4c9d2f6b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer") as batch:
        batch.add_column(sa.Column("profile_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("printer") as batch:
        batch.drop_column("profile_id")

"""Scan action per NFC reader (assign scanned spools to a printer tool).

Revision ID: 502c5a8076cb
Revises: 215d4773bc90
Create Date: 2026-11-14 22:44:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "502c5a8076cb"
down_revision = "215d4773bc90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nfc_reader",
        sa.Column("instance_id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=True),
        sa.Column("tool", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("instance_id"),
    )


def downgrade() -> None:
    op.drop_table("nfc_reader")

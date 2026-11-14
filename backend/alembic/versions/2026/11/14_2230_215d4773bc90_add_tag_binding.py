"""NFC tag UID assignments to spools or filament profiles.

Revision ID: 215d4773bc90
Revises: f8b5d1e3a7c9
Create Date: 2026-11-14 22:30:33.629670
"""

import sqlalchemy as sa

from alembic import op

revision = "215d4773bc90"
down_revision = "f8b5d1e3a7c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tag_binding",
        sa.Column("uid", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("spool_id", sa.Integer(), nullable=True),
        sa.Column("profile_id", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(spool_id IS NULL) <> (profile_id IS NULL)",
            name="ck_tag_binding_one_target",
        ),
        sa.PrimaryKeyConstraint("uid"),
    )


def downgrade() -> None:
    op.drop_table("tag_binding")

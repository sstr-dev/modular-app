"""Built-in spool inventory used while no FilaMan/Spoolman is configured.

Revision ID: c4e9a1f7b3d2
Revises: 502c5a8076cb
Create Date: 2026-11-15 12:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "c4e9a1f7b3d2"
down_revision = "502c5a8076cb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "local_spool",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=True),
        sa.Column("vendor", sa.String(length=128), nullable=True),
        sa.Column("material", sa.String(length=64), nullable=True),
        sa.Column("color_hex", sa.String(length=7), nullable=True),
        sa.Column("initial_weight", sa.Float(), nullable=True),
        sa.Column("remaining_weight", sa.Float(), nullable=True),
        sa.Column("spool_weight", sa.Float(), nullable=True),
        sa.Column("diameter_mm", sa.Float(), nullable=True),
        sa.Column("density", sa.Float(), nullable=True),
        sa.Column("location", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["filament_profile.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("local_spool")

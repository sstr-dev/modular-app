"""Print cost calculation: price settings, printer and material cost fields,
measured energy and cost snapshot per print.

Revision ID: e1f7b3c5a9d2
Revises: d6e2a9c4f170
Create Date: 2026-11-14 11:03:00
"""

import sqlalchemy as sa

from alembic import op

revision = "e1f7b3c5a9d2"
down_revision = "d6e2a9c4f170"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "printer_cost_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("energy_price_per_kwh", sa.Float(), nullable=False),
        sa.Column("filament_price_per_kg", sa.Float(), nullable=False),
        sa.Column("power_watts", sa.Float(), nullable=False),
        sa.Column("hourly_rate", sa.Float(), nullable=False),
        sa.Column("filament_diameter_mm", sa.Float(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_printer_cost_settings_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.add_column(sa.Column("power_watts", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("hourly_rate", sa.Float(), nullable=True))
    with op.batch_alter_table("filament_type", schema=None) as batch_op:
        batch_op.add_column(sa.Column("price_per_kg", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("density", sa.Float(), nullable=True))
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("energy_kwh", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("cost", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_column("cost")
        batch_op.drop_column("energy_kwh")
    with op.batch_alter_table("filament_type", schema=None) as batch_op:
        batch_op.drop_column("density")
        batch_op.drop_column("price_per_kg")
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_column("hourly_rate")
        batch_op.drop_column("power_watts")
    op.drop_table("printer_cost_settings")

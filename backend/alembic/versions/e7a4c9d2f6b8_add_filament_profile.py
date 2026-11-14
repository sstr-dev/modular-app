"""Filament profiles: print settings per filament product (local or synced).

Revision ID: e7a4c9d2f6b8
Revises: d6f3b8c1e5a7
Create Date: 2026-11-15 10:00:00
"""

import sqlalchemy as sa

from alembic import op

revision = "e7a4c9d2f6b8"
down_revision = "d6f3b8c1e5a7"
branch_labels = None
depends_on = None

NUMBERS = (
    "density",
    "nozzle_temp_min",
    "nozzle_temp_max",
    "bed_temp_min",
    "bed_temp_max",
    "chamber_temp",
    "fan_min_percent",
    "fan_max_percent",
    "drying_temp",
    "drying_hours",
    "max_volumetric_speed",
    "flow_ratio",
    "pressure_advance",
    "filament_weight_g",
    "spool_weight_g",
    "price_per_kg",
)


def upgrade() -> None:
    op.create_table(
        "filament_profile",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("external_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("manufacturer", sa.String(length=128), nullable=True),
        sa.Column("material", sa.String(length=64), nullable=False),
        sa.Column("color_name", sa.String(length=64), nullable=True),
        sa.Column("color_hex", sa.String(length=7), nullable=True),
        sa.Column("sku", sa.String(length=128), nullable=True),
        sa.Column("diameter_mm", sa.Float(), nullable=False),
        *(sa.Column(name, sa.Float(), nullable=True) for name in NUMBERS),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider", "external_id", name="uq_filament_profile_provider_external"
        ),
    )
    op.create_index("ix_filament_profile_material", "filament_profile", ["material"])


def downgrade() -> None:
    op.drop_index("ix_filament_profile_material", table_name="filament_profile")
    op.drop_table("filament_profile")

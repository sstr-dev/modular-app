"""Smart-plug energy meter per printer (Home Assistant entities).

Revision ID: f2a8c4d6b1e3
Revises: e1f7b3c5a9d2
Create Date: 2026-11-14 11:18:00
"""

import sqlalchemy as sa

from alembic import op

revision = "f2a8c4d6b1e3"
down_revision = "e1f7b3c5a9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.add_column(sa.Column("energy_meter", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_column("energy_meter")

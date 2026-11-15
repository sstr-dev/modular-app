"""Camera of a printer (stream/snapshot URLs, read by the backend's proxy).

Revision ID: f4a9c2e7b1d3
Revises: e3c8f5a2d9b4
Create Date: 2026-11-15 20:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "f4a9c2e7b1d3"
down_revision = "e3c8f5a2d9b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer") as batch_op:
        batch_op.add_column(sa.Column("camera", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("printer") as batch_op:
        batch_op.drop_column("camera")

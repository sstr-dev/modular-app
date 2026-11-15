"""Price and sealed state of local spools.

Revision ID: d7b2e4a9c1f6
Revises: c4e9a1f7b3d2
Create Date: 2026-11-15 15:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "d7b2e4a9c1f6"
down_revision = "c4e9a1f7b3d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.add_column(sa.Column("price", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("sealed", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.drop_column("sealed")
        batch_op.drop_column("price")

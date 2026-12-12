"""Per-user UI appearance (colour mode, accent, base tint, radius).

Revision ID: 557f020ea30c
Revises: 46b7f0433bf4
Create Date: 2026-12-12 13:33:30.903859

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "557f020ea30c"
down_revision = "46b7f0433bf4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.add_column(sa.Column("appearance", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_column("appearance")

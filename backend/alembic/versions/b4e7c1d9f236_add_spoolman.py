"""Add Spoolman spool assignment and per-print usage reporting."""

import sqlalchemy as sa

from alembic import op

revision = "b4e7c1d9f236"
down_revision = "a9d2e6b4c871"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.add_column(sa.Column("spoolman_spool_id", sa.Integer(), nullable=True))
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("spoolman_spool_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("spoolman_reported_mm", sa.Float(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_column("spoolman_reported_mm")
        batch_op.drop_column("spoolman_spool_id")
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_column("spoolman_spool_id")

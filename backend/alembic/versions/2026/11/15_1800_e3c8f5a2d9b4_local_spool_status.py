"""Local spools get FilaMan's life-cycle status instead of sealed/archived.

Revision ID: e3c8f5a2d9b4
Revises: d7b2e4a9c1f6
Create Date: 2026-11-15 18:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "e3c8f5a2d9b4"
down_revision = "d7b2e4a9c1f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.add_column(
            sa.Column(
                "status", sa.String(length=32), nullable=False, server_default="active"
            )
        )
    op.execute("UPDATE local_spool SET status = 'new' WHERE sealed")
    op.execute("UPDATE local_spool SET status = 'archived' WHERE archived")
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.drop_column("sealed")
        batch_op.drop_column("archived")


def downgrade() -> None:
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.add_column(
            sa.Column("sealed", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column(
                "archived", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
    op.execute("UPDATE local_spool SET sealed = status = 'new'")
    op.execute("UPDATE local_spool SET archived = status = 'archived'")
    with op.batch_alter_table("local_spool") as batch_op:
        batch_op.drop_column("status")

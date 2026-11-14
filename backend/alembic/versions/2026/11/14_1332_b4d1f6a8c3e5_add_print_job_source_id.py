"""Printer history job ID on recorded prints (history import).

Revision ID: b4d1f6a8c3e5
Revises: a3c9e5f7b2d4
Create Date: 2026-11-14 13:32:00
"""

import sqlalchemy as sa

from alembic import op

revision = "b4d1f6a8c3e5"
down_revision = "a3c9e5f7b2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("source_job_id", sa.String(length=128), nullable=True)
        )
        batch_op.create_index(
            "uq_print_job_printer_source",
            ["printer_id", "source_job_id"],
            unique=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_index("uq_print_job_printer_source")
        batch_op.drop_column("source_job_id")

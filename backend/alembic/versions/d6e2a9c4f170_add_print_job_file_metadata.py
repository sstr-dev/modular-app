"""Slicer metadata of the printed file reported by the agent (e.g. .bgcode).

Revision ID: d6e2a9c4f170
Revises: c3d8f1a6b2e9
Create Date: 2026-11-12 08:00:00
"""

import sqlalchemy as sa

from alembic import op

revision = "d6e2a9c4f170"
down_revision = "c3d8f1a6b2e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("file_metadata", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_column("file_metadata")

"""Sliding sessions: the previous token stays valid briefly after a refresh.

Revision ID: c1f7a3d9e5b2
Revises: b8d4f2a6c9e1
Create Date: 2026-11-15 23:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "c1f7a3d9e5b2"
down_revision = "b8d4f2a6c9e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user_session") as batch_op:
        batch_op.add_column(
            sa.Column("previous_token_hash", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "previous_valid_until", sa.DateTime(timezone=True), nullable=True
            )
        )
        batch_op.create_index(
            "ix_user_session_previous_token_hash", ["previous_token_hash"]
        )


def downgrade() -> None:
    with op.batch_alter_table("user_session") as batch_op:
        batch_op.drop_index("ix_user_session_previous_token_hash")
        batch_op.drop_column("previous_valid_until")
        batch_op.drop_column("previous_token_hash")

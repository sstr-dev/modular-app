"""Add opt-in trusted browser-app content.

Revision ID: c92f7a31e805
Revises: b83e16a9c204
"""

import sqlalchemy as sa

from alembic import op

revision = "c92f7a31e805"
down_revision = "b83e16a9c204"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column(
            "trusted_content", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("applications", "trusted_content")

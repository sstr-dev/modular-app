"""Add per-app maximized frame preference."""

import sqlalchemy as sa

from alembic import op

revision = "d07b2c84a916"
down_revision = "c92f7a31e805"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column(
            "frame_maximized", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("applications", "frame_maximized")

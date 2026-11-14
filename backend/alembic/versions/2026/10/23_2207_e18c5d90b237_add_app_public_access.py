"""Add opt-in public browser-app access."""

import sqlalchemy as sa

from alembic import op

revision = "e18c5d90b237"
down_revision = "d07b2c84a916"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column(
            "public_access", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("applications", "public_access")

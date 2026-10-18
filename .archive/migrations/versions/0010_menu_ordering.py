"""Persist shared menu ordering from the navigation editor."""

import sqlalchemy as sa
from alembic import op

revision = "0010_menu_ordering"
down_revision = "0009_application_menu"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "menu_ordering",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("priorities", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("menu_ordering")

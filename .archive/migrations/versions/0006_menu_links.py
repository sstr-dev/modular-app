"""Add persistent custom navigation."""

import sqlalchemy as sa
from alembic import op

revision: str = "0006_menu_links"
down_revision: str | None = "0005_task_progress"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Keep built-in navigation in code and custom links in the database."""
    op.create_table(
        "menu_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("group", sa.String(100), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("embedded", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    """Remove saved custom links."""
    op.drop_table("menu_links")

"""Add optional symbols and accessible icon-only menu entries."""

import sqlalchemy as sa
from alembic import op

revision: str = "0007_menu_icons"
down_revision: str | None = "0006_menu_links"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Existing entries keep their text labels."""
    op.add_column("menu_links", sa.Column("icon", sa.String(32), nullable=True))
    op.add_column(
        "menu_links",
        sa.Column("icon_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    """Remove icon presentation without losing links."""
    with op.batch_alter_table("menu_links") as batch:
        batch.drop_column("icon_only")
        batch.drop_column("icon")

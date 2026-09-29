"""Add reusable namespaced JSON storage."""

import sqlalchemy as sa
from alembic import op

revision = "0011_datastore"
down_revision = "0010_menu_ordering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datastore_namespaces",
        sa.Column("name", sa.String(255), primary_key=True),
    )
    op.create_table(
        "datastore_items",
        sa.Column("namespace", sa.String(255), sa.ForeignKey(
            "datastore_namespaces.name", ondelete="CASCADE"
        ), primary_key=True),
        sa.Column("key", sa.String(255), primary_key=True),
        sa.Column("value", sa.JSON(none_as_null=False), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("datastore_items")
    op.drop_table("datastore_namespaces")

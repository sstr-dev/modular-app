"""Add shared namespaced JSON datastore."""

import sqlalchemy as sa
from alembic import op

revision = "a30e7f12d459"
down_revision = "f29d6e01c348"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datastore_namespace",
        sa.Column("name", sa.String(255), primary_key=True),
    )
    op.create_table(
        "datastore_item",
        sa.Column(
            "namespace",
            sa.String(255),
            sa.ForeignKey("datastore_namespace.name", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(255), primary_key=True),
        sa.Column("value", sa.JSON(none_as_null=False), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("datastore_item")
    op.drop_table("datastore_namespace")

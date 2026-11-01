"""Add optional OIDC login button icon URL."""

import sqlalchemy as sa

from alembic import op

revision = "a27d9b456f81"
down_revision = "f16c8a345e70"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("oidc_settings", sa.Column("icon_url", sa.String(500), nullable=True))


def downgrade():
    with op.batch_alter_table("oidc_settings") as batch:
        batch.drop_column("icon_url")

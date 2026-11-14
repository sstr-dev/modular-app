"""Add unique provider slugs for OIDC callbacks."""

import sqlalchemy as sa

from alembic import op

revision = "b38e0c567a92"
down_revision = "a27d9b456f81"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("oidc_settings", sa.Column("slug", sa.String(100), nullable=True))
    table = sa.table(
        "oidc_settings",
        sa.column("id", sa.Integer()),
        sa.column("slug", sa.String(100)),
    )
    connection = op.get_bind()
    for provider_id in connection.execute(sa.select(table.c.id)).scalars().all():
        connection.execute(
            table.update()
            .where(table.c.id == provider_id)
            .values(slug=f"provider-{provider_id}")
        )
    with op.batch_alter_table("oidc_settings") as batch:
        batch.alter_column("slug", existing_type=sa.String(100), nullable=False)
        batch.create_index("ix_oidc_settings_slug", ["slug"], unique=True)


def downgrade():
    with op.batch_alter_table("oidc_settings") as batch:
        batch.drop_index("ix_oidc_settings_slug")
        batch.drop_column("slug")

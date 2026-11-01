"""Prepare multiple OIDC providers and optional discovery URLs."""

import sqlalchemy as sa

from alembic import op

revision = "f16c8a345e70"
down_revision = "e05b7f234d69"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("oidc_settings") as batch:
        batch.drop_constraint("ck_oidc_settings_singleton", type_="check")
        batch.add_column(sa.Column("discovery_url", sa.String(500), nullable=True))
    with op.batch_alter_table("oidc_auth_states") as batch:
        batch.add_column(sa.Column("provider_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_oidc_auth_states_provider",
            "oidc_settings",
            ["provider_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_oidc_auth_states_provider_id", ["provider_id"])
    op.execute(
        sa.text(
            "UPDATE oidc_auth_states SET provider_id = 1 WHERE EXISTS (SELECT 1 FROM oidc_settings WHERE id = 1)"
        )
    )


def downgrade():
    if (
        op.get_bind()
        .execute(sa.text("SELECT COUNT(*) FROM oidc_settings WHERE id <> 1"))
        .scalar()
    ):
        raise RuntimeError("Remove additional OIDC configurations before downgrading")
    with op.batch_alter_table("oidc_auth_states") as batch:
        batch.drop_index("ix_oidc_auth_states_provider_id")
        batch.drop_constraint("fk_oidc_auth_states_provider", type_="foreignkey")
        batch.drop_column("provider_id")
    with op.batch_alter_table("oidc_settings") as batch:
        batch.drop_column("discovery_url")
        batch.create_check_constraint("ck_oidc_settings_singleton", "id = 1")

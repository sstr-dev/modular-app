"""Bind OIDC linking to an authenticated local session."""

import sqlalchemy as sa

from alembic import op

revision = "e61b3f890d25"
down_revision = "d50a2e789c14"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("oidc_auth_states") as batch:
        batch.add_column(sa.Column("link_session_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column("link_claims", sa.JSON(none_as_null=True), nullable=True)
        )
        batch.create_foreign_key(
            "fk_oidc_state_link_session",
            "user_session",
            ["link_session_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade():
    with op.batch_alter_table("oidc_auth_states") as batch:
        batch.drop_constraint("fk_oidc_state_link_session", type_="foreignkey")
        batch.drop_column("link_claims")
        batch.drop_column("link_session_id")

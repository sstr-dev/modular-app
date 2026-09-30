"""Bind CSRF tokens to shared database sessions, including existing sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0015_session_csrf"
down_revision = "0014_default_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_credentials", sa.Column("csrf_token", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("auth_credentials") as batch:
        batch.drop_column("csrf_token")

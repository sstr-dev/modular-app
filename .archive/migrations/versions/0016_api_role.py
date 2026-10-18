"""Add a least-privilege role for technical users, preserving existing configuration."""

import sqlalchemy as sa
from alembic import op

revision = "0016_api_role"
down_revision = "0015_session_csrf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    roles = sa.table(
        "auth_roles",
        sa.column("key", sa.String),
        sa.column("name", sa.String),
        sa.column("permissions", sa.JSON),
    )
    connection = op.get_bind()
    if connection.scalar(sa.select(roles.c.key).where(roles.c.key == "api")) is None:
        connection.execute(roles.insert().values(key="api", name="API users", permissions=[]))


def downgrade() -> None:
    # Role assignments and administrator edits must survive a rollback.
    pass

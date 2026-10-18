"""Seed default roles, preserving existing role configuration and memberships."""

import sqlalchemy as sa
from alembic import op

revision = "0014_default_roles"
down_revision = "0013_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    roles = sa.table(
        "auth_roles",
        sa.column("key", sa.String),
        sa.column("name", sa.String),
        sa.column("permissions", sa.JSON),
    )
    defaults = (
        ("guest", "Guests", []),
        (
            "user",
            "Users",
            [
                "module:notes:read",
                "module:notes:write",
                "module:tasks:read",
                "module:tasks:write",
                "module:webapps:read",
                "workers:read",
            ],
        ),
        ("admin", "Administrators", ["*"]),
    )
    connection = op.get_bind()
    for key, name, permissions in defaults:
        if connection.scalar(sa.select(roles.c.key).where(roles.c.key == key)) is None:
            connection.execute(roles.insert().values(key=key, name=name, permissions=permissions))


def downgrade() -> None:
    # Preserve role edits and user assignments; the previous schema supports these rows.
    pass

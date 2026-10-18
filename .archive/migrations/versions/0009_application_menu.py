"""Expose existing applications as editable navigation entries grouped by category."""

from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

revision = "0009_application_menu"
down_revision = "0008_application_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    applications = sa.table(
        "applications", sa.column("id"), sa.column("name"), sa.column("category")
    )
    links = sa.table(
        "menu_links",
        sa.column("id", sa.Uuid()),
        sa.column("title"),
        sa.column("url"),
        sa.column("group"),
        sa.column("position"),
        sa.column("embedded", sa.Boolean()),
        sa.column("enabled", sa.Boolean()),
        sa.column("icon_only", sa.Boolean()),
        sa.column("application_id"),
    )
    linked = set(connection.scalars(sa.select(links.c.application_id)))
    for position, app in enumerate(
        connection.execute(sa.select(applications).order_by(applications.c.name))
    ):
        if app.id in linked:
            continue
        connection.execute(
            links.insert().values(
                id=uuid5(NAMESPACE_URL, f"modular-app:application-menu:{app.id}"),
                title=app.name,
                url="",
                group=f"Apps / {app.category or 'Other'}"[:100],
                position=position,
                embedded=True,
                enabled=True,
                icon_only=False,
                application_id=app.id,
            )
        )


def downgrade() -> None:
    """Preserve operator-editable navigation data on downgrade."""

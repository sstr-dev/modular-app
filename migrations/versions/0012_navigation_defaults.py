"""Move built-in navigation icon defaults into the shared DataStore."""

import sqlalchemy as sa
from alembic import op

revision = "0012_navigation_defaults"
down_revision = "0011_datastore"
branch_labels = None
depends_on = None

NAMESPACE = "navigation.defaults"
ICONS = {
    "/": "heroicons:home",
    "/tasks/examples": "heroicons:queue-list",
    "/tasks/workers": "heroicons:queue-list",
    "/tasks/history": "heroicons:queue-list",
    "/tools/websocket": "heroicons:code-bracket",
    "/tools/datastore": "heroicons:code-bracket",
    "/tools/docs": "heroicons:code-bracket",
    "/tools/flask": "heroicons:code-bracket",
    "/settings/menu": "heroicons:cog-6-tooth",
    "/webapps": "▦",
    "/notes": "heroicons:link",
    "group:Taskmanager": "heroicons:queue-list",
    "group:Apps": "▦",
}


def upgrade() -> None:
    connection = op.get_bind()
    namespaces = sa.table("datastore_namespaces", sa.column("name", sa.String))
    items = sa.table(
        "datastore_items",
        sa.column("namespace", sa.String),
        sa.column("key", sa.String),
        sa.column("value", sa.JSON),
    )
    if (
        connection.scalar(sa.select(namespaces.c.name).where(namespaces.c.name == NAMESPACE))
        is None
    ):
        connection.execute(namespaces.insert().values(name=NAMESPACE))
    existing = set(connection.scalars(sa.select(items.c.key).where(items.c.namespace == NAMESPACE)))
    rows = [
        {"namespace": NAMESPACE, "key": key, "value": {"icon": icon}}
        for key, icon in ICONS.items()
        if key not in existing
    ]
    if rows:
        connection.execute(items.insert(), rows)


def downgrade() -> None:
    # Keep configuration data on downgrade: users may have customized these defaults.
    # Revision 0011 owns the tables and removes them when downgrading further.
    pass

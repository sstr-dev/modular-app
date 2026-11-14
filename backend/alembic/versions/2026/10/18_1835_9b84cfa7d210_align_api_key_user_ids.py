"""Align previously created SQLite API-key user IDs with UUID users.

Revision ID: 9b84cfa7d210
Revises: 84657b2aa3ef
"""

import uuid

import sqlalchemy as sa
from alembic import op

revision = "9b84cfa7d210"
down_revision = "84657b2aa3ef"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        return
    columns = sa.inspect(connection).get_columns("apikey")
    owner_column = next(column for column in columns if column["name"] == "user_id")
    if not isinstance(owner_column["type"], sa.Integer):
        return

    users = {
        uuid.UUID(str(row[0])).hex
        for row in connection.execute(sa.text('SELECT id FROM "user"'))
    }
    owners = []
    for key_id, owner_id in connection.execute(
        sa.text("SELECT id, user_id FROM apikey")
    ):
        try:
            owner_uuid = uuid.UUID(str(owner_id)).hex
        except ValueError as exc:
            raise RuntimeError(
                "API-key owner IDs must be mapped to existing user UUIDs before migration"
            ) from exc
        if owner_uuid not in users:
            raise RuntimeError(
                "An API key references a missing user; repair its owner before migration"
            )
        owners.append({"key_id": key_id, "owner_id": owner_uuid})

    with op.batch_alter_table("apikey") as batch:
        batch.alter_column(
            "user_id",
            existing_type=sa.Integer(),
            type_=sa.Uuid(),
            existing_nullable=False,
        )
    if owners:
        connection.execute(
            sa.text("UPDATE apikey SET user_id=:owner_id WHERE id=:key_id"), owners
        )


def downgrade():
    # The corrected predecessor already creates UUID user IDs. Keep that schema.
    pass

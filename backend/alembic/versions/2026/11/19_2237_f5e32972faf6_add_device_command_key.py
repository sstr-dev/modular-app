"""add device command key

Revision ID: f5e32972faf6
Revises: 4b2f6ceb66e3
Create Date: 2026-11-19 22:37:01.199244

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = 'f5e32972faf6'
down_revision = '4b2f6ceb66e3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "command_key",
                sqlmodel.sql.sqltypes.AutoString(length=512),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.drop_column("command_key")

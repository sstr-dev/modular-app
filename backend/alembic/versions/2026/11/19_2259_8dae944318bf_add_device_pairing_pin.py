"""add device pairing pin

Revision ID: 8dae944318bf
Revises: f5e32972faf6
Create Date: 2026-11-19 22:59:05.390406

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = '8dae944318bf'
down_revision = 'f5e32972faf6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("device_pairing", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "pin_salt", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=True
            )
        )
        batch_op.add_column(
            sa.Column(
                "pin_hash", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=True
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("device_pairing", schema=None) as batch_op:
        batch_op.drop_column("pin_hash")
        batch_op.drop_column("pin_salt")

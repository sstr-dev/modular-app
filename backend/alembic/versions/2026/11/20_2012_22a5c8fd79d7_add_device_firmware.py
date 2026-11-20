"""add device firmware

Revision ID: 22a5c8fd79d7
Revises: 8dae944318bf
Create Date: 2026-11-20 20:12:48.892002

"""

from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = "22a5c8fd79d7"
down_revision = "8dae944318bf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_firmware",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column(
            "version", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False
        ),
        sa.Column("chip", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("board", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=True),
        sa.Column(
            "filename", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=False
        ),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column(
            "sha256", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False
        ),
        sa.Column("notes", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column(
            "uploaded_by", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("device_firmware", schema=None) as batch_op:
        batch_op.create_index("ix_device_firmware_sha256", ["sha256"], unique=False)
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "firmware_update",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("device", schema=None) as batch_op:
        batch_op.drop_column("firmware_update")
    with op.batch_alter_table("device_firmware", schema=None) as batch_op:
        batch_op.drop_index("ix_device_firmware_sha256")
    op.drop_table("device_firmware")

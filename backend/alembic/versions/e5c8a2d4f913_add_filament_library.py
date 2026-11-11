"""Add filament library and loaded filament per printer."""

import sqlalchemy as sa
import sqlmodel.sql.sqltypes

from alembic import op

revision = "e5c8a2d4f913"
down_revision = "d4b9e3f1a702"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "filament_type",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "filament_color",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("type_id", sa.Uuid(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column(
            "hex_color", sqlmodel.sql.sqltypes.AutoString(length=7), nullable=True
        ),
        sa.ForeignKeyConstraint(["type_id"], ["filament_type.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("type_id", "name"),
    )
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "loaded_material",
                sqlmodel.sql.sqltypes.AutoString(length=64),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "loaded_color",
                sqlmodel.sql.sqltypes.AutoString(length=64),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_column("loaded_color")
        batch_op.drop_column("loaded_material")
    op.drop_table("filament_color")
    op.drop_table("filament_type")

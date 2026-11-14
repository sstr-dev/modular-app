"""Add print file library."""

import sqlalchemy as sa
import sqlmodel.sql.sqltypes

from alembic import op

revision = "f7a3c9e1b285"
down_revision = "e5c8a2d4f913"
branch_labels = None
depends_on = None


def _text(length: int) -> sqlmodel.sql.sqltypes.AutoString:
    return sqlmodel.sql.sqltypes.AutoString(length=length)


def upgrade() -> None:
    op.create_table(
        "print_file",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("filename", _text(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", _text(64), nullable=False),
        sa.Column("slicer", _text(128), nullable=True),
        sa.Column("printer_model", _text(128), nullable=True),
        sa.Column("filament_type", _text(64), nullable=True),
        sa.Column("estimated_seconds", sa.Float(), nullable=True),
        sa.Column("filament_used_mm", sa.Float(), nullable=True),
        sa.Column("filament_used_g", sa.Float(), nullable=True),
        sa.Column("layer_height", sa.Float(), nullable=True),
        sa.Column("nozzle_diameter", sa.Float(), nullable=True),
        sa.Column("parts_per_plate", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("uploaded_by", _text(255), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_print_file_filename", "print_file", ["filename"])


def downgrade() -> None:
    op.drop_index("ix_print_file_filename", table_name="print_file")
    op.drop_table("print_file")

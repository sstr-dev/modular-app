"""Add production projects, parts, part files and dispatches."""

import sqlalchemy as sa
import sqlmodel.sql.sqltypes

from alembic import op

revision = "a9d2e6b4c871"
down_revision = "f7a3c9e1b285"
branch_labels = None
depends_on = None


def _text(length: int) -> sqlmodel.sql.sqltypes.AutoString:
    return sqlmodel.sql.sqltypes.AutoString(length=length)


def upgrade() -> None:
    op.create_table(
        "production_project",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", _text(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", _text(16), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("auto_dispatch", sa.Boolean(), nullable=False),
        sa.Column("printer_group", _text(128), nullable=True),
        sa.Column("filament_type", _text(64), nullable=True),
        sa.Column("filament_color", _text(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_production_project_status", "production_project", ["status"])
    op.create_table(
        "production_part",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", _text(128), nullable=False),
        sa.Column("target_qty", sa.Integer(), nullable=False),
        sa.Column("completed_qty", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["production_project.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_production_part_project_id", "production_part", ["project_id"])
    op.create_table(
        "production_part_file",
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["part_id"], ["production_part.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["file_id"], ["print_file.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("part_id", "file_id"),
    )
    op.create_table(
        "production_dispatch",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("part_id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("print_job_id", sa.Uuid(), nullable=True),
        sa.Column("filename", _text(255), nullable=False),
        sa.Column("parts_per_plate", sa.Integer(), nullable=False),
        sa.Column("status", _text(32), nullable=False),
        sa.Column("good_qty", sa.Integer(), nullable=True),
        sa.Column("error", _text(1024), nullable=True),
        sa.Column("automatic", sa.Boolean(), nullable=False),
        sa.Column("actor", _text(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["part_id"], ["production_part.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["printer_id"], ["printer.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["print_file.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["print_job_id"], ["print_job.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_production_dispatch_part_id", "production_dispatch", ["part_id"]
    )
    op.create_index(
        "ix_production_dispatch_printer_status",
        "production_dispatch",
        ["printer_id", "status"],
    )


def downgrade() -> None:
    op.drop_table("production_dispatch")
    op.drop_table("production_part_file")
    op.drop_table("production_part")
    op.drop_table("production_project")

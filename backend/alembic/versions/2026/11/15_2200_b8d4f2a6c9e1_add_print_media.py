"""Print media: camera snapshot at print end and timelapse per camera.

Revision ID: b8d4f2a6c9e1
Revises: a6c3e8f1d2b7
Create Date: 2026-11-15 22:00:00.000000
"""

import sqlalchemy as sa

from alembic import op

revision = "b8d4f2a6c9e1"
down_revision = "a6c3e8f1d2b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "print_media",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "job_id",
            sa.Uuid(),
            sa.ForeignKey("print_job.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("camera_id", sa.String(length=32), nullable=False),
        sa.Column("camera_name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("media_type", sa.String(length=64), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("frames", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_print_media_job_id", "print_media", ["job_id"])


def downgrade() -> None:
    op.drop_index("ix_print_media_job_id", table_name="print_media")
    op.drop_table("print_media")

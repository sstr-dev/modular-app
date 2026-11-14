"""Multi-tool printers (e.g. Prusa INDX) and provider-neutral spool inventory.

- printer: tool_count, tool_slots (tools 1..n-1); spoolman_spool_id becomes
  spool_id with spool_provider ("spoolman" for existing assignments).
- print_job: per-tool filament_usage and usage_recorded_at replace
  spoolman_spool_id/spoolman_reported_mm; reported usage is carried over.
- print_file: tool_count and per-tool tools from the slicer metadata.

Revision ID: c3d8f1a6b2e9
Revises: a8ef22756b74
Create Date: 2026-11-12 06:49:00
"""

import sqlalchemy as sa

from alembic import op

revision = "c3d8f1a6b2e9"
down_revision = "a8ef22756b74"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.alter_column("spoolman_spool_id", new_column_name="spool_id")
        batch_op.add_column(
            sa.Column("spool_provider", sa.String(length=32), nullable=True)
        )
        batch_op.add_column(
            sa.Column("tool_count", sa.Integer(), nullable=False, server_default="1")
        )
        batch_op.add_column(
            sa.Column("tool_slots", sa.JSON(), nullable=False, server_default="{}")
        )
    op.execute(
        "UPDATE printer SET spool_provider = 'spoolman' WHERE spool_id IS NOT NULL"
    )

    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("filament_usage", sa.JSON(), nullable=False, server_default="[]")
        )
        batch_op.add_column(
            sa.Column("usage_recorded_at", sa.DateTime(timezone=True), nullable=True)
        )
    jobs = sa.table(
        "print_job",
        sa.column("id", sa.Uuid()),
        sa.column("finished_at", sa.DateTime(timezone=True)),
        sa.column("spoolman_spool_id", sa.Integer()),
        sa.column("spoolman_reported_mm", sa.Float()),
        sa.column("filament_usage", sa.JSON()),
        sa.column("usage_recorded_at", sa.DateTime(timezone=True)),
    )
    connection = op.get_bind()
    reported = connection.execute(
        sa.select(
            jobs.c.id,
            jobs.c.finished_at,
            jobs.c.spoolman_spool_id,
            jobs.c.spoolman_reported_mm,
        ).where(jobs.c.spoolman_reported_mm.is_not(None))
    ).all()
    for row in reported:
        connection.execute(
            jobs.update()
            .where(jobs.c.id == row.id)
            .values(
                filament_usage=[
                    {
                        "tool": 0,
                        "used_mm": row.spoolman_reported_mm,
                        "used_g": None,
                        "material": None,
                        "color": None,
                        "spool_provider": "spoolman",
                        "spool_id": row.spoolman_spool_id,
                        "reported": True,
                        "error": None,
                    }
                ],
                usage_recorded_at=row.finished_at,
            )
        )
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_column("spoolman_reported_mm")
        batch_op.drop_column("spoolman_spool_id")

    with op.batch_alter_table("print_file", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tool_count", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("tools", sa.JSON(), nullable=False, server_default="[]")
        )


def downgrade() -> None:
    with op.batch_alter_table("print_file", schema=None) as batch_op:
        batch_op.drop_column("tools")
        batch_op.drop_column("tool_count")

    # Per-tool usage is reduced to tool 0's Spoolman report.
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("spoolman_spool_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("spoolman_reported_mm", sa.Float(), nullable=True)
        )
    jobs = sa.table(
        "print_job",
        sa.column("id", sa.Uuid()),
        sa.column("spoolman_spool_id", sa.Integer()),
        sa.column("spoolman_reported_mm", sa.Float()),
        sa.column("filament_usage", sa.JSON()),
    )
    connection = op.get_bind()
    for row in connection.execute(sa.select(jobs.c.id, jobs.c.filament_usage)).all():
        entry = next(
            (
                item
                for item in row.filament_usage or []
                if item.get("spool_provider") == "spoolman" and item.get("reported")
            ),
            None,
        )
        if entry:
            connection.execute(
                jobs.update()
                .where(jobs.c.id == row.id)
                .values(
                    spoolman_spool_id=entry.get("spool_id"),
                    spoolman_reported_mm=entry.get("used_mm"),
                )
            )
    with op.batch_alter_table("print_job", schema=None) as batch_op:
        batch_op.drop_column("usage_recorded_at")
        batch_op.drop_column("filament_usage")

    op.execute(
        "UPDATE printer SET spool_id = NULL "
        "WHERE spool_provider IS NOT NULL AND spool_provider <> 'spoolman'"
    )
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_column("tool_slots")
        batch_op.drop_column("tool_count")
        batch_op.drop_column("spool_provider")
        batch_op.alter_column("spool_id", new_column_name="spoolman_spool_id")

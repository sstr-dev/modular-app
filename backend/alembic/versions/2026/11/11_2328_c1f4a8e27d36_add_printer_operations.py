"""Add printer operational state, recorded prints, printer log and operate permission."""

import sqlalchemy as sa
import sqlmodel.sql.sqltypes

from alembic import op

revision = "c1f4a8e27d36"
down_revision = "b7c4e2a91d05"
branch_labels = None
depends_on = None

permissions = sa.table(
    "permissions",
    sa.column("id", sa.Integer()),
    sa.column("key", sa.String()),
    sa.column("description", sa.Text()),
    sa.column("category", sa.String()),
    sa.column("is_system", sa.Boolean()),
)
roles = sa.table("roles", sa.column("id", sa.Integer()), sa.column("key", sa.String()))
role_permissions = sa.table(
    "role_permissions",
    sa.column("role_id", sa.Integer()),
    sa.column("permission_id", sa.Integer()),
)
KEY = "printers:operate"


def upgrade() -> None:
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_active", sa.Boolean(), nullable=False, server_default=sa.true()
            )
        )
        batch_op.add_column(
            sa.Column(
                "is_held", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch_op.add_column(
            sa.Column("decommissioned_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "decommission_note",
                sqlmodel.sql.sqltypes.AutoString(length=2000),
                nullable=True,
            )
        )
        batch_op.create_index(
            batch_op.f("ix_printer_is_active"), ["is_active"], unique=False
        )

    op.create_table(
        "print_job",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column(
            "filename", sqlmodel.sql.sqltypes.AutoString(length=1024), nullable=False
        ),
        sa.Column("state", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column(
            "message", sqlmodel.sql.sqltypes.AutoString(length=4096), nullable=True
        ),
        sa.Column("progress", sa.Float(), nullable=True),
        sa.Column("print_duration", sa.Float(), nullable=True),
        sa.Column("estimated_duration", sa.Float(), nullable=True),
        sa.Column("filament_used_mm", sa.Float(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["printer_id"], ["printer.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_print_job_printer_started", "print_job", ["printer_id", "started_at"]
    )
    op.create_table(
        "printer_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("printer_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("actor", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["printer_id"], ["printer.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_printer_log_printer_created", "printer_log", ["printer_id", "created_at"]
    )

    op.bulk_insert(
        permissions,
        [
            {
                "key": KEY,
                "description": "Hold, decommission, annotate and pause/resume/cancel printers",
                "category": "printers",
                "is_system": True,
            }
        ],
    )
    for role in ("user", "admin"):
        op.execute(
            role_permissions.insert().from_select(
                ["role_id", "permission_id"],
                sa.select(roles.c.id, permissions.c.id)
                .select_from(roles.join(permissions, sa.true()))
                .where(roles.c.key == role, permissions.c.key == KEY),
            )
        )


def downgrade() -> None:
    ids = sa.select(permissions.c.id).where(permissions.c.key == KEY)
    for table_name in ("role_permissions", "user_permissions"):
        links = sa.table(table_name, sa.column("permission_id", sa.Integer()))
        op.execute(links.delete().where(links.c.permission_id.in_(ids)))
    op.execute(permissions.delete().where(permissions.c.key == KEY))
    op.drop_index("ix_printer_log_printer_created", table_name="printer_log")
    op.drop_table("printer_log")
    op.drop_index("ix_print_job_printer_started", table_name="print_job")
    op.drop_table("print_job")
    with op.batch_alter_table("printer", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_printer_is_active"))
        batch_op.drop_column("decommission_note")
        batch_op.drop_column("decommissioned_at")
        batch_op.drop_column("is_held")
        batch_op.drop_column("is_active")

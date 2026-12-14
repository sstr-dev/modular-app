"""add maintenance templates

Revision ID: 34480c53f942
Revises: 681fa05d117f
Create Date: 2026-12-15 00:35:29.216671

"""

from alembic import op
import sqlalchemy as sa
import sqlmodel.sql.sqltypes


# revision identifiers, used by Alembic.
revision = "34480c53f942"
down_revision = "681fa05d117f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "maintenance_template",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=128), nullable=False),
        sa.Column("tasks", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('printer', 'asset')", name="ck_maintenance_template_kind"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "name", name="uq_maintenance_template_kind_name"),
    )


def downgrade():
    op.drop_table("maintenance_template")

"""Add the browser-app catalog, durable jobs, and catalog permissions.

Revision ID: b83e16a9c204
Revises: a6d942c8e103
"""

import sqlalchemy as sa

from alembic import op

revision = "b83e16a9c204"
down_revision = "a6d942c8e103"
branch_labels = None
depends_on = None

permissions = sa.table(
    "permissions",
    sa.column("id", sa.Integer()),
    sa.column("key", sa.String(100)),
    sa.column("description", sa.Text()),
    sa.column("category", sa.String(50)),
    sa.column("is_system", sa.Boolean()),
)
roles = sa.table(
    "roles", sa.column("id", sa.Integer()), sa.column("key", sa.String(50))
)
role_permissions = sa.table(
    "role_permissions",
    sa.column("role_id", sa.Integer()),
    sa.column("permission_id", sa.Integer()),
)


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(2000), nullable=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("icon", sa.String(100), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("homepage", sa.String(2048), nullable=False),
        sa.Column("embedded", sa.Boolean(), nullable=False),
        sa.Column("entrypoint", sa.String(200), nullable=False),
        sa.Column("install_method", sa.String(32), nullable=False),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("asset_pattern", sa.String(200), nullable=False),
        sa.Column("strip_directory", sa.String(200), nullable=False),
        sa.Column("entry_pattern", sa.String(200), nullable=False),
        sa.Column("check_interval", sa.Float(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("current_generation", sa.String(32), nullable=True),
        sa.Column("previous_generation", sa.String(32), nullable=True),
        sa.Column("version", sa.String(255), nullable=True),
        sa.Column("backup_version", sa.String(255), nullable=True),
        sa.Column("latest_version", sa.String(255), nullable=True),
        sa.Column("last_check", sa.Float(), nullable=True),
        sa.Column("last_update", sa.Float(), nullable=True),
        sa.Column("error", sa.String(2000), nullable=True),
    )
    op.create_table(
        "application_jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(64),
            sa.ForeignKey("applications.id"),
            nullable=False,
        ),
        sa.Column("active_application_id", sa.String(64), nullable=True),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("task_id", sa.String(32), nullable=False),
        sa.Column("application_revision", sa.Integer(), nullable=False),
        sa.Column("archive_name", sa.String(36), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("error", sa.String(2000), nullable=True),
        sa.UniqueConstraint("active_application_id"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_application_jobs_status",
        ),
        sa.CheckConstraint(
            "operation IN ('install', 'update', 'check', 'rollback')",
            name="ck_application_jobs_operation",
        ),
        sa.CheckConstraint(
            "(status IN ('queued', 'running') AND active_application_id IS NOT NULL "
            "AND active_application_id = application_id) OR "
            "(status IN ('succeeded', 'failed') AND active_application_id IS NULL)",
            name="ck_application_jobs_active_slot",
        ),
    )
    op.create_index(
        "ix_application_jobs_application_id", "application_jobs", ["application_id"]
    )
    op.bulk_insert(
        permissions,
        [
            {
                "key": "apps:launch:*",
                "description": "Launch all enabled applications",
                "category": "apps",
                "is_system": True,
            },
            {
                "key": "apps:read",
                "description": "Read the application catalog",
                "category": "apps",
                "is_system": True,
            },
            {
                "key": "apps:manage",
                "description": "Manage applications and release jobs",
                "category": "apps",
                "is_system": True,
            },
        ],
    )
    for role_key, keys in (
        ("viewer", ["apps:read"]),
        ("user", ["apps:read"]),
        ("admin", ["apps:read", "apps:manage", "apps:launch:*"]),
    ):
        op.execute(
            role_permissions.insert().from_select(
                ["role_id", "permission_id"],
                sa.select(roles.c.id, permissions.c.id)
                .select_from(roles.join(permissions, sa.true()))
                .where(roles.c.key == role_key, permissions.c.key.in_(keys)),
            )
        )


def downgrade() -> None:
    op.drop_index("ix_application_jobs_application_id", table_name="application_jobs")
    op.drop_table("application_jobs")
    # Remove module-owned launch permissions before dropping their catalog.
    applications = sa.table("applications", sa.column("id", sa.String(64)))
    launch_keys = sa.select(sa.literal("apps:launch:") + applications.c.id)
    op.execute(
        permissions.delete().where(
            permissions.c.is_system.is_(True),
            sa.or_(
                permissions.c.key.in_(["apps:read", "apps:manage", "apps:launch:*"]),
                permissions.c.key.in_(launch_keys),
            ),
        )
    )
    op.drop_table("applications")

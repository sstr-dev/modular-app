import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.models import mapper_registry
from app.modules.registry import load_models

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def migrated_database(tmp_path):
    path = tmp_path / "migrations.db"
    # Subprocess settings are isolated from the application and fixture caches.
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{path}"}

    def migrate(command, revision):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", command, revision],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    engine = create_engine(f"sqlite:///{path}")
    try:
        yield engine, migrate
    finally:
        engine.dispose()


def test_full_migration_chain_and_downgrade(migrated_database):
    engine, migrate = migrated_database
    migrate("upgrade", "head")
    load_models()
    assert set(inspect(engine).get_table_names()) - {"alembic_version"} == set(
        mapper_registry.metadata.tables
    )
    with engine.connect() as connection:
        permissions = set(
            connection.execute(text("SELECT key FROM permissions")).scalars()
        )
        assert {
            "notes:read",
            "notes:write",
            "notes:delete",
            "printers:read",
            "printers:details",
            "printers:operate",
        } <= permissions
    migrate("downgrade", "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    migrate("upgrade", "head")
    assert "datastore_item" in inspect(engine).get_table_names()


def test_datastore_values_and_cascade_after_migration(migrated_database):
    engine, migrate = migrated_database
    migrate("upgrade", "a30e7f12d459")
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO datastore_namespace (name) VALUES ('plugin')")
        )
        connection.execute(
            text(
                "INSERT INTO datastore_item (namespace, key, value) VALUES ('plugin', 'key', :value)"
            ),
            {"value": '{"shared": [1, null]}'},
        )
    migrate("upgrade", "head")
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT value FROM datastore_item WHERE key = 'key'")
            ).scalar_one()
            == '{"shared": [1, null]}'
        )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.execute(
            text("DELETE FROM datastore_namespace WHERE name = 'plugin'")
        )
        assert (
            connection.execute(text("SELECT COUNT(*) FROM datastore_item")).scalar_one()
            == 0
        )


def test_plugin_table_upgrade_and_downgrade(migrated_database):
    engine, migrate = migrated_database
    migrate("upgrade", "a30e7f12d459")
    assert "plugin" not in inspect(engine).get_table_names()
    migrate("upgrade", "head")
    columns = {column["name"] for column in inspect(engine).get_columns("plugin")}
    assert columns == {
        "id",
        "enabled",
        "show_in_nav",
        "config",
        "created_at",
        "updated_at",
    }
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM plugin")).scalar_one() == 0
    migrate("downgrade", "a30e7f12d459")
    assert "plugin" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM datastore_namespace")
            ).scalar_one()
            == 0
        )
    migrate("upgrade", "head")
    assert "plugin" in inspect(engine).get_table_names()


def test_oidc_schema_and_admin_permissions(migrated_database):
    engine, migrate = migrated_database
    migrate("upgrade", "b72e4c901a36")
    assert "oidc_settings" not in inspect(engine).get_table_names()
    migrate("upgrade", "head")
    columns = {
        column["name"] for column in inspect(engine).get_columns("oidc_settings")
    }
    assert {"auto_create_users", "groups_claim", "group_role_mapping"} <= columns
    with engine.connect() as connection:
        keys = set(
            connection.execute(
                text(
                    "SELECT key FROM permissions WHERE category = 'oidc' AND is_system = true"
                )
            ).scalars()
        )
        assert keys == {"oidc:read", "oidc:write"}
        grants = set(
            connection.execute(
                text(
                    "SELECT r.key, p.key FROM role_permissions rp "
                    "JOIN roles r ON r.id = rp.role_id "
                    "JOIN permissions p ON p.id = rp.permission_id WHERE p.category = 'oidc'"
                )
            ).all()
        )
        assert grants == {("admin", "oidc:read"), ("admin", "oidc:write")}
    migrate("downgrade", "b72e4c901a36")
    assert "oidc_settings" not in inspect(engine).get_table_names()
    assert "oidc_auth_states" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert (
            connection.execute(
                text(
                    "SELECT COUNT(*) FROM permissions WHERE key IN ('oidc:read', 'oidc:write')"
                )
            ).scalar_one()
            == 0
        )
    migrate("upgrade", "head")

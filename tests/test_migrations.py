"""Exercise real Alembic upgrade/downgrade/autogeneration on an empty SQLite database."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


def test_migration_roundtrip_and_model_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "nested" / "migrated.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{path}")
    try:
        assert "task_records" in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                ScriptDirectory.from_config(config).get_current_head()
            )
        assert {"icon", "icon_only"} <= {
            column["name"] for column in inspect(engine).get_columns("menu_links")
        }
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text("SELECT count(*) FROM menu_links WHERE application_id IS NOT NULL")
                )
                == 9
            )
        command.check(config)
        command.downgrade(config, "base")
        assert "task_records" not in inspect(engine).get_table_names()
        command.upgrade(config, "head")
        assert "task_records" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_payload_migration_preserves_legacy_task_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    config = Config("alembic.ini")
    command.upgrade(config, "0001_task_records")
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO task_records "
                    "(id, celery_task_id, task_type, status, created_at, updated_at) "
                    "VALUES ('00000000000000000000000000000001', 'legacy-task', "
                    "'app.tasks.example', 'SUCCESS', '2026-01-01', '2026-01-01')"
                )
            )
        command.upgrade(config, "head")
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT celery_task_id, status, payload FROM task_records")
            ).one()
            assert tuple(row) == ("legacy-task", "SUCCESS", None)
        command.downgrade(config, "0001_task_records")
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM task_records")) == 1
    finally:
        engine.dispose()

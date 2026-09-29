"""Transfer tests; set TEST_TRANSFER_POSTGRES_URL to an empty disposable database."""

import asyncio
import importlib.util
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, null, select

from app.core.database.session import Database
from app.modules.registry import registered_metadata

spec = importlib.util.spec_from_file_location(
    "transfer_database", Path(__file__).resolve().parents[1] / "scripts/transfer_database.py"
)
assert spec and spec.loader
transfer_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transfer_script)


def test_url_validation(tmp_path: Path) -> None:
    assert transfer_script.normalize_url("postgresql://user:secret@host/db").startswith(
        "postgresql+asyncpg://"
    )
    assert transfer_script.normalize_url(f"sqlite:///{tmp_path / 'data.db'}").startswith(
        "sqlite+aiosqlite:///"
    )
    for url in ["sqlite:///:memory:", "mysql://host/db"]:
        with pytest.raises(ValueError):
            transfer_script.normalize_url(url)


async def test_refuse_same_backend_and_missing_source(tmp_path: Path) -> None:
    sqlite = f"sqlite:///{tmp_path / 'missing.db'}"
    with pytest.raises(ValueError, match="opposite"):
        await transfer_script.transfer(sqlite, f"sqlite:///{tmp_path / 'target.db'}")
    with pytest.raises(ValueError, match="does not exist"):
        await transfer_script.transfer(sqlite, "postgresql://localhost/missing")
    assert not (tmp_path / "missing.db").exists()


def test_postgres_sqlite_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    postgres_url = os.environ.get("TEST_TRANSFER_POSTGRES_URL")
    if not postgres_url:
        pytest.skip("Set TEST_TRANSFER_POSTGRES_URL to an empty disposable PostgreSQL database")
    source_path = tmp_path / "source.db"
    source_url = f"sqlite+aiosqlite:///{source_path}"
    target_url = f"sqlite+aiosqlite:///{tmp_path / 'roundtrip.db'}"
    monkeypatch.setenv("DATABASE_URL", source_url)
    command.upgrade(Config("alembic.ini"), "head")
    prepared_url = f"sqlite+aiosqlite:///{tmp_path / 'prepared.db'}"
    monkeypatch.setenv("DATABASE_URL", prepared_url)
    command.upgrade(Config("alembic.ini"), "head")
    monkeypatch.setenv("DATABASE_URL", source_url)
    metadata = registered_metadata()
    tables = metadata.tables
    task_id, worker_id = uuid4(), uuid4()
    now = datetime.now(UTC)
    engine = create_engine(f"sqlite:///{source_path}")
    with engine.begin() as connection:
        connection.execute(tables["datastore_namespaces"].insert(), {"name": "notes"})
        connection.execute(
            tables["datastore_items"].insert(),
            [
                {
                    "namespace": "notes",
                    "key": "json",
                    "value": {"text": "ä", "nested": [1, True, None]},
                },
                {"namespace": "notes", "key": "null", "value": None},
            ],
        )
        connection.execute(
            tables["menu_ordering"].insert(),
            {"id": 7, "mode": "manual", "priorities": {"/notes": 1}},
        )
        connection.execute(
            tables["worker_records"].insert(),
            {"id": worker_id, "last_seen": now, "snapshot": {"name": "worker"}},
        )
        connection.execute(
            tables["task_records"].insert().values(result=null()),
            {
                "id": task_id,
                "celery_task_id": str(task_id),
                "task_type": "example",
                "status": "SUCCESS",
                "created_at": now,
                "updated_at": now,
                "payload": None,
            },
        )
    engine.dispose()

    async def run() -> None:
        postgres = Database(transfer_script.normalize_url(postgres_url))
        try:
            async with postgres.engine.connect() as connection:
                assert await connection.run_sync(lambda conn: inspect(conn).get_table_names()) == []
            original_copy = transfer_script.copy_tables

            async def fail_after_copy(*args: object, **kwargs: object) -> None:
                await original_copy(*args, **kwargs)
                raise RuntimeError("simulated failure before commit")

            with monkeypatch.context() as patch:
                patch.setattr(transfer_script, "copy_tables", fail_after_copy)
                with pytest.raises(RuntimeError, match="simulated"):
                    await transfer_script.transfer(source_url, postgres_url, batch_size=1)
            async with postgres.engine.connect() as connection:
                assert await connection.run_sync(lambda conn: inspect(conn).get_table_names()) == []
            first = await transfer_script.transfer(source_url, postgres_url, batch_size=1)
            with pytest.raises(ValueError, match="empty"):
                await transfer_script.transfer(source_url, postgres_url)
            async with postgres.engine.connect() as connection:
                ordering = tables["menu_ordering"]
                next_id = await connection.scalar(
                    ordering.insert().values(mode="name", priorities={}).returning(ordering.c.id)
                )
                assert next_id == 8
                await connection.rollback()
            # Prepared PostgreSQL: reject existing rows unless replacement is explicit.
            with pytest.raises(ValueError, match="Target contains data"):
                await transfer_script.transfer(source_url, postgres_url, data_only=True)
            with monkeypatch.context() as patch:
                patch.setattr(transfer_script, "copy_tables", fail_after_copy)
                with pytest.raises(RuntimeError, match="simulated"):
                    await transfer_script.transfer(
                        source_url, postgres_url, data_only=True, replace_data=True
                    )
            async with postgres.engine.connect() as connection:
                assert await connection.scalar(select(tables["task_records"].c.id)) == task_id
            copied = await transfer_script.transfer(
                source_url, postgres_url, data_only=True, replace_data=True
            )
            assert copied == {
                name: count for name, count in first.items() if name != "alembic_version"
            }
            # Real Alembic-prepared SQLite contains seed rows; preserve them on failure.
            with pytest.raises(ValueError, match="Target contains data"):
                await transfer_script.transfer(postgres_url, prepared_url, data_only=True)
            with monkeypatch.context() as patch:
                patch.setattr(transfer_script, "copy_tables", fail_after_copy)
                with pytest.raises(RuntimeError, match="simulated"):
                    await transfer_script.transfer(
                        postgres_url, prepared_url, data_only=True, replace_data=True
                    )
            prepared = Database(prepared_url)
            try:
                async with prepared.engine.connect() as connection:
                    assert await connection.scalar(select(tables["task_records"].c.id)) is None
                    assert await connection.scalar(select(tables["applications"].c.id)) is not None
            finally:
                await prepared.close()
            assert (
                await transfer_script.transfer(
                    postgres_url, prepared_url, data_only=True, replace_data=True
                )
                == copied
            )
            second = await transfer_script.transfer(postgres_url, target_url, batch_size=2)
            assert first == second
            roundtrip = Database(target_url)
            try:
                async with roundtrip.engine.connect() as connection:
                    items = (await connection.execute(select(tables["datastore_items"]).where(
                        tables["datastore_items"].c.namespace == "notes"
                    ))).mappings()
                    assert {item["key"]: item["value"] for item in items} == {
                        "json": {"text": "ä", "nested": [1, True, None]},
                        "null": None,
                    }
                    task = tables["task_records"]
                    row = (await connection.execute(select(task))).mappings().one()
                    assert row["id"] == task_id
                    assert row["created_at"].replace(tzinfo=UTC) == now
                    assert await connection.scalar(select(task.c.result.is_(None))) is True
                    assert await connection.scalar(select(task.c.payload.is_(None))) is False
            finally:
                await roundtrip.close()
            # A failed PostgreSQL -> SQLite copy must also roll back DDL and data.
            failed_url = f"sqlite+aiosqlite:///{tmp_path / 'failed.db'}"
            with monkeypatch.context() as patch:
                patch.setattr(transfer_script, "copy_tables", fail_after_copy)
                with pytest.raises(RuntimeError, match="simulated"):
                    await transfer_script.transfer(postgres_url, failed_url)
            failed = Database(failed_url)
            try:
                async with failed.engine.connect() as connection:
                    assert (
                        await connection.run_sync(lambda conn: inspect(conn).get_table_names())
                        == []
                    )
            finally:
                await failed.close()
        finally:
            await postgres.close()

    asyncio.run(run())


def test_cli_target_defaults_to_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def fake_transfer(source: str, target: str, batch_size: int, **options: bool) -> dict:
        calls.append((source, target, options))
        return {}

    monkeypatch.delenv("TARGET_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///configured.db")
    monkeypatch.setattr(transfer_script, "transfer", fake_transfer)
    monkeypatch.setattr(
        "sys.argv", ["transfer_database.py", "--source", "postgresql://old/db", "--data-only"]
    )
    assert transfer_script.main() == 0
    assert calls == [
        (
            "postgresql://old/db",
            "sqlite+aiosqlite:///configured.db",
            {"data_only": True, "replace_data": False},
        )
    ]
    monkeypatch.setenv("TARGET_DATABASE_URL", "sqlite:///override.db")
    assert transfer_script.main() == 0
    assert calls[-1][1] == "sqlite:///override.db"

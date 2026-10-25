#!/usr/bin/env python3
"""Copy the complete application database between PostgreSQL and SQLite.

Run with the project virtualenv; --help describes configuration. The source must
be at Alembic head. Full transfers require a target without tables; --data-only
uses an existing schema at head. Stop application writers for the final cutover.
"""

import argparse
import asyncio
import os
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    event,
    func,
    inspect,
    null,
    select,
    text,
)
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import DatabaseSettings, get_database_settings
from app.core.database import configure_sqlite
from app.core.models import mapper_registry
from app.modules.registry import load_models


def registered_metadata() -> MetaData:
    """Copy current model metadata; never add Alembic tables to application metadata."""
    load_models()
    metadata = MetaData()
    for table in mapper_registry.metadata.tables.values():
        table.to_metadata(metadata)
    return metadata


def database_engine(url: str):
    engine = create_async_engine(url)
    if engine.dialect.name == "sqlite":
        event.listen(engine.sync_engine, "connect", configure_sqlite)
    return engine


def prepare_database_directory(url: str) -> None:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)


def normalize_url(value: str) -> str:
    """Accept ordinary URLs as well as the application's async driver URLs."""
    try:
        normalized = DatabaseSettings(_env_file=None, DATABASE_URL=value).DATABASE_URL
        url = make_url(normalized)
        if url.get_backend_name() == "sqlite":
            if not url.database or url.database == ":memory:" or url.query:
                raise ValueError()
            path = Path(url.database)
            if not path.is_absolute():
                path = ROOT / "backend" / path
            url = url.set(database=str(path.resolve()))
        return url.render_as_string(hide_password=False)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "Use a valid PostgreSQL URL or file-backed SQLite URL"
        ) from exc


def inventory(connection: Connection) -> dict[str, set[str]]:
    inspector = inspect(connection)
    if inspector.get_view_names():
        raise ValueError(
            "Views are not supported; use a database containing only application tables"
        )
    return {
        name: {column["name"] for column in inspector.get_columns(name)}
        for name in inspector.get_table_names()
    }


async def reset_sequences(connection: AsyncConnection, metadata: MetaData) -> None:
    """Advance PostgreSQL serial sequences after inserting explicit primary keys."""
    if connection.dialect.name != "postgresql":
        return
    for table in metadata.sorted_tables:
        column = table.autoincrement_column
        if column is None:
            continue
        qualified = connection.dialect.identifier_preparer.format_table(table)
        sequence = await connection.scalar(
            text("SELECT pg_get_serial_sequence(:table, :column)"),
            {"table": qualified, "column": column.name},
        )
        if sequence:
            maximum = await connection.scalar(select(func.max(column)))
            # Unlike setval(), ALTER SEQUENCE rolls back if the transfer fails.
            next_value = max(maximum or 0, 0) + 1
            await connection.exec_driver_sql(
                f"ALTER SEQUENCE {sequence} RESTART WITH {next_value}"
            )


async def copy_tables(
    source: AsyncConnection,
    target: AsyncConnection,
    metadata: MetaData,
    batch_size: int,
) -> dict[str, int]:
    """Use model types to translate UUID, JSON, booleans and UTC timestamps."""
    counts: dict[str, int] = {}
    for table in metadata.sorted_tables:
        json_columns = [
            column for column in table.columns if isinstance(column.type, JSON)
        ]
        markers = [
            column.is_(None).label(f"__sql_null_{i}")
            for i, column in enumerate(json_columns)
        ]
        count = 0
        async with source.stream(select(table, *markers)) as result:
            async for batch in result.mappings().partitions(
                min(batch_size, max(1, 30000 // len(table.columns)))
            ):
                groups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
                for row in batch:
                    values = dict(row)
                    sql_nulls = tuple(
                        column.name
                        for i, column in enumerate(json_columns)
                        if values.pop(f"__sql_null_{i}")
                    )
                    for name in sql_nulls:
                        values.pop(name)
                    for column in table.columns:
                        value = values.get(column.name)
                        if (
                            isinstance(column.type, DateTime)
                            and isinstance(value, datetime)
                            and column.type.timezone
                        ):
                            values[column.name] = (
                                value.replace(tzinfo=UTC)
                                if value.tzinfo is None
                                else value.astimezone(UTC)
                            )
                    groups[sql_nulls].append(values)
                for sql_nulls, rows in groups.items():
                    statement = table.insert().values(
                        {name: null() for name in sql_nulls}
                    )
                    await target.execute(statement, rows)
                count += len(batch)
        actual = await target.scalar(select(func.count()).select_from(table))
        if actual != count:
            raise ValueError(f"Row count mismatch for {table.name}")
        counts[table.name] = count
    return counts


async def transfer(
    source_url: str,
    target_url: str,
    batch_size: int = 500,
    *,
    data_only: bool = False,
    replace_data: bool = False,
) -> dict[str, int]:
    """Validate before writing; commit all target rows together or roll them back."""
    if replace_data and not data_only:
        raise ValueError("--replace-data requires --data-only")
    source_url, target_url = normalize_url(source_url), normalize_url(target_url)
    source_backend = make_url(source_url).get_backend_name()
    target_backend = make_url(target_url).get_backend_name()
    if source_backend == target_backend:
        raise ValueError(
            "Choose opposite database types: PostgreSQL to SQLite or SQLite to PostgreSQL"
        )
    if batch_size < 1 or batch_size > 1000:
        raise ValueError("Batch size must be between 1 and 1000")
    if source_backend == "sqlite" and not await asyncio.to_thread(
        Path(str(make_url(source_url).database)).is_file
    ):
        raise ValueError("Source SQLite file does not exist")
    metadata = registered_metadata()
    if any(table.schema for table in metadata.tables.values()):
        raise ValueError("Custom SQL schemas are not supported")
    version = Table(
        "alembic_version", metadata, Column("version_num", String(32), primary_key=True)
    )
    heads = set(
        ScriptDirectory.from_config(
            Config(str(ROOT / "backend" / "alembic.ini"))
        ).get_heads()
    )
    source = database_engine(source_url)
    target = database_engine(target_url)
    try:
        async with source.connect() as reader:
            if source_backend == "postgresql":
                reader = await reader.execution_options(
                    isolation_level="REPEATABLE READ"
                )
                await reader.execute(text("SET TRANSACTION READ ONLY"))
            else:
                await reader.exec_driver_sql("PRAGMA query_only=ON")
                await reader.exec_driver_sql("BEGIN")
            expected = {
                table.name: set(table.columns.keys())
                for table in metadata.tables.values()
            }
            if await reader.run_sync(inventory) != expected:
                raise ValueError(
                    "Source schema differs from registered models; check app.modules.registry"
                )
            if set(await reader.scalars(select(version.c.version_num))) != heads:
                raise ValueError(
                    "Upgrade the source to Alembic head before transferring"
                )
            prepare_database_directory(target_url)
            async with target.begin() as writer:
                if target_backend == "sqlite":
                    await writer.exec_driver_sql("BEGIN IMMEDIATE")
                target_inventory = await writer.run_sync(inventory)
                if data_only:
                    if target_inventory != expected:
                        raise ValueError(
                            "Target schema differs; run Alembic upgrade head first"
                        )
                    if target_backend == "postgresql":
                        names = ", ".join(
                            writer.dialect.identifier_preparer.format_table(table)
                            for table in metadata.sorted_tables
                        )
                        await writer.exec_driver_sql(
                            f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE"
                        )
                    if (
                        set(await writer.scalars(select(version.c.version_num)))
                        != heads
                    ):
                        raise ValueError(
                            "Upgrade the target to Alembic head before transferring"
                        )
                    # The prepared schema and its Alembic revision remain untouched.
                    metadata.remove(version)
                    if replace_data:
                        for table in reversed(metadata.sorted_tables):
                            await writer.execute(table.delete())
                    else:
                        for table in metadata.sorted_tables:
                            if await writer.scalar(
                                select(func.count()).select_from(table)
                            ):
                                raise ValueError(
                                    "Target contains data (possibly Alembic seed rows); "
                                    "use --data-only --replace-data to replace all target data"
                                )
                else:
                    if target_inventory:
                        raise ValueError(
                            "Target must be empty; use --data-only for an existing schema"
                        )
                    await writer.run_sync(metadata.create_all)
                counts = await copy_tables(reader, writer, metadata, batch_size)
                await reset_sequences(writer, metadata)
            return counts
    finally:
        await source.dispose()
        await target.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        default=os.environ.get("SOURCE_DATABASE_URL"),
        help="Source URL (or SOURCE_DATABASE_URL)",
    )
    parser.add_argument(
        "--target",
        default=os.environ.get("TARGET_DATABASE_URL"),
        help="Target URL (TARGET_DATABASE_URL, otherwise DATABASE_URL from settings)",
    )
    parser.add_argument(
        "--batch-size", type=int, default=500, help="Rows per batch, 1-1000"
    )
    parser.add_argument(
        "--data-only",
        action="store_true",
        help="Copy data into an existing schema already at Alembic head",
    )
    parser.add_argument(
        "--replace-data",
        action="store_true",
        help="With --data-only, replace ALL target rows, including seed data",
    )
    args = parser.parse_args()
    if not args.source:
        parser.error("Supply --source or SOURCE_DATABASE_URL")
    if args.replace_data and not args.data_only:
        parser.error("--replace-data requires --data-only")
    try:
        target_url = args.target or get_database_settings().DATABASE_URL
        counts = asyncio.run(
            transfer(
                args.source,
                target_url,
                args.batch_size,
                data_only=args.data_only,
                replace_data=args.replace_data,
            )
        )
    except ValidationError:
        print("Transfer refused: invalid database settings", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Transfer refused: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 -- CLI boundary must not expose credentials
        # Driver exception text may expose credentials or database contents.
        print(
            f"Transfer failed ({type(error).__name__}); target changes rolled back.",
            file=sys.stderr,
        )
        return 1
    for table, count in counts.items():
        print(f"{table}: {count} rows")
    print("Transfer complete. Update DATABASE_URL before restarting the application.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

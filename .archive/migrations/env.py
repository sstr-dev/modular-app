"""Run the same metadata and async database configuration as the application."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from app.config.settings import Settings
from app.core.database.session import Database, prepare_database_directory
from app.modules.registry import registered_metadata

settings = Settings()
target_metadata = registered_metadata()


def run_sync_migrations(connection: Connection) -> None:
    """Use batch-compatible migrations for SQLite and normal DDL for PostgreSQL."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    """Dispose the migration engine before closing its private event loop."""
    prepare_database_directory(settings.database_url)
    database = Database(settings.database_url)
    try:
        async with database.engine.connect() as connection:
            await connection.run_sync(run_sync_migrations)
    finally:
        await database.close()


if context.is_offline_mode():
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(run_online())

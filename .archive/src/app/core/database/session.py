"""Own an engine per process/event loop and sessions per transaction."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def prepare_database_directory(database_url: str) -> None:
    """Create SQLite's parent directory without creating a database schema."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
        Path(str(url.database)).parent.mkdir(parents=True, exist_ok=True)


def _configure_sqlite(connection: Any, _: Any) -> None:
    """Enable relational integrity and bounded lock waiting on every connection."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


class Database:
    """Own an async SQLAlchemy engine for one process and event loop.

    Args:
        database_url: SQLAlchemy URL using an async database driver.

    Usage:
        Share this instance within a lifespan; use transaction() for each unit
        of work and await close() before its event loop shuts down.
    """

    def __init__(self, database_url: str) -> None:
        self.engine = create_async_engine(database_url, pool_pre_ping=True)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine.sync_engine, "connect", _configure_sqlite)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Open an independent transaction and close its session on exit.

        Yields:
            AsyncSession committed on success and rolled back on exceptions or
            cancellation. Use with ``async with database.transaction() as session``.
        """
        async with self.sessions.begin() as session:
            yield session

    async def close(self) -> None:
        """Release the engine inside the event loop that used it."""
        await self.engine.dispose()

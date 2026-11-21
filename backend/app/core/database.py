"""Explicitly owned async database resources; no engine is created on import."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import DatabaseSettings
from app.modules.registry import load_models

# What database_scope yields: `async with factory() as session`.
type SessionFactory = async_sessionmaker[AsyncSession]


def configure_sqlite(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@asynccontextmanager
async def database_scope(
    config: DatabaseSettings,
) -> AsyncIterator[SessionFactory]:
    load_models()
    url = make_url(config.DATABASE_URL)
    if (
        url.get_backend_name() == "sqlite"
        and url.database
        and url.database != ":memory:"
    ):
        from asyncio import to_thread

        await to_thread(Path(url.database).parent.mkdir, parents=True, exist_ok=True)
    engine = create_async_engine(url, pool_pre_ping=True, echo=config.SQLALCHEMY_ECHO)
    if url.get_backend_name() == "sqlite":
        event.listen(engine.sync_engine, "connect", configure_sqlite)
    try:
        yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    finally:
        await engine.dispose()


async def commit(session: AsyncSession) -> None:
    """Rollback failed writes before reporting a conflict to the caller."""
    from sqlalchemy.exc import IntegrityError

    from app.core.exceptions import DomainError

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise DomainError(
            status_code=409, detail="The operation conflicts with existing data"
        ) from exc

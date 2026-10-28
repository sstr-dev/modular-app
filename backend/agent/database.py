"""Async SQLite cache, separate from the backend database and its migrations."""

import asyncio
import json
import os
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import URL, delete, event, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from agent.models import Namespace, NamespaceItem, mapper_registry


class Cache:
    def __init__(self, path: Path):
        self.path = path
        self.engine = create_async_engine(
            URL.create("sqlite+aiosqlite", database=str(path)), pool_pre_ping=True
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.lock = asyncio.Lock()

        @event.listens_for(self.engine.sync_engine, "connect")
        def configure(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    def prepare_file(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)

    async def __aenter__(self):
        try:
            await asyncio.to_thread(self.prepare_file)
            async with self.engine.begin() as connection:
                await connection.run_sync(mapper_registry.metadata.create_all)
                # Upgrade the earlier cache schema without discarding JSON values.
                table_info = await connection.exec_driver_sql("PRAGMA table_info(item)")
                columns = {row["name"] for row in table_info.mappings()}
                if "expires_at" in columns:
                    await connection.exec_driver_sql(
                        "DROP INDEX IF EXISTS ix_item_expires_at"
                    )
                    await connection.exec_driver_sql(
                        "ALTER TABLE item DROP COLUMN expires_at"
                    )
                if "updated_at" in columns:
                    await connection.exec_driver_sql(
                        "ALTER TABLE item DROP COLUMN updated_at"
                    )
            return self
        except BaseException:
            await self.engine.dispose()
            raise

    async def __aexit__(self, *_exc):
        await self.engine.dispose()

    def namespace(self, name: str) -> CacheNamespace:
        if not name or len(name) > 256:
            raise ValueError("Invalid cache namespace")
        return CacheNamespace(self, name)


class CacheNamespace:
    def __init__(self, cache: Cache, name: str):
        self.cache, self.name = cache, name

    async def get(self, key: str) -> JsonValue:
        async with self.cache.sessions() as session:
            return await session.scalar(
                select(NamespaceItem.value).where(
                    NamespaceItem.namespace == self.name,
                    NamespaceItem.key == key,
                )
            )

    async def items(self) -> dict[str, JsonValue]:
        async with self.cache.sessions() as session:
            rows = await session.execute(
                select(NamespaceItem.key, NamespaceItem.value)
                .where(NamespaceItem.namespace == self.name)
                .order_by(NamespaceItem.key)
            )
            return dict(rows.all())

    async def put(self, key: str, value: JsonValue) -> None:
        if not key or len(key) > 256:
            raise ValueError("Invalid cache key")
        json.dumps(value, allow_nan=False)
        async with self.cache.lock, self.cache.sessions.begin() as session:
            await session.execute(
                insert(Namespace).values(name=self.name).on_conflict_do_nothing()
            )
            statement = insert(NamespaceItem).values(
                namespace=self.name, key=key, value=value
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[NamespaceItem.namespace, NamespaceItem.key],
                    set_={"value": statement.excluded.value},
                )
            )

    async def delete(self, key: str) -> None:
        async with self.cache.lock, self.cache.sessions.begin() as session:
            await session.execute(
                delete(NamespaceItem).where(
                    NamespaceItem.namespace == self.name, NamespaceItem.key == key
                )
            )

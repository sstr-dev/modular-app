"""Transactional JSON datastore manager for modules and plugins."""

import json
from typing import Any

from pydantic import JsonValue
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.datastore.models import Namespace, NamespaceItem
from app.modules.datastore.schemas import validate_name


class DataStore:
    """Store JSON values under namespace/key pairs using independent transactions.

    Each call owns its transaction; pass the application's shared session factory.
    Missing items raise KeyError; stored JSON null returns None.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    @staticmethod
    def _insert(session: AsyncSession) -> Any:
        dialect = session.get_bind().dialect.name
        if dialect == "sqlite":
            return sqlite_insert
        if dialect == "postgresql":
            return pg_insert
        raise ValueError(f"Unsupported datastore database: {dialect}")

    async def register_namespace(self, namespace: str) -> None:
        """Register a namespace idempotently, including when it has no items."""
        async with self.session_factory.begin() as session:
            await session.exec(
                self._insert(session)(Namespace)
                .values(name=validate_name(namespace))
                .on_conflict_do_nothing(index_elements=["name"])
            )

    async def list_namespaces(self) -> list[str]:
        """Return registered namespace names in ascending order, including empty ones."""
        async with self.session_factory.begin() as session:
            return list(
                (
                    await session.exec(select(Namespace.name).order_by(Namespace.name))
                ).all()
            )

    async def get_namespace(self, namespace: str) -> dict[str, JsonValue]:
        """Return all key/value pairs ordered by key.

        Args:
            namespace: Namespace to read; an absent or empty namespace returns {}.
        """
        async with self.session_factory.begin() as session:
            rows = await session.exec(
                select(NamespaceItem.key, NamespaceItem.value)
                .where(NamespaceItem.namespace == validate_name(namespace))
                .order_by(NamespaceItem.key)
            )
            return dict(rows.all())

    async def get_item(self, namespace: str, key: str) -> JsonValue:
        """Return the stored JSON value, including None for JSON null.

        Args:
            namespace: Namespace containing the item.
            key: Item identifier within that namespace.

        Raises:
            KeyError: No item exists for the namespace/key pair.
        """
        async with self.session_factory.begin() as session:
            item = await session.get(
                NamespaceItem, (validate_name(namespace), validate_name(key))
            )
            if item is None:
                raise KeyError((namespace, key))
            return item.value

    async def set_item(self, namespace: str, key: str, value: JsonValue) -> None:
        """Atomically create the namespace and insert or replace an item.

        Args:
            namespace: Namespace to register if absent.
            key: Item identifier to insert or replace.
            value: JSON-compatible value; NaN and infinity are rejected before writes.

        Raises:
            ValueError: An identifier is invalid or value contains non-finite numbers.
            TypeError: Value cannot be serialized as JSON.
        """
        namespace, key = validate_name(namespace), validate_name(key)
        # Reject nonportable JSON before any database writes.
        json.dumps(value, allow_nan=False)
        async with self.session_factory.begin() as session:
            await session.exec(
                self._insert(session)(Namespace)
                .values(name=namespace)
                .on_conflict_do_nothing(index_elements=["name"])
            )
            statement = self._insert(session)(NamespaceItem).values(
                namespace=namespace, key=key, value=value
            )
            await session.exec(
                statement.on_conflict_do_update(
                    index_elements=["namespace", "key"],
                    set_={"value": statement.excluded.value},
                )
            )

    async def delete_item(self, namespace: str, key: str | None = None) -> int:
        """Delete matching items while keeping their namespace registered.

        Args:
            namespace: Namespace to delete items from.
            key: Single item to delete; None deletes every item in the namespace.

        Returns:
            Number of deleted items; zero when nothing matched.
        """
        statement = delete(NamespaceItem).where(
            NamespaceItem.namespace == validate_name(namespace)
        )
        if key is not None:
            statement = statement.where(NamespaceItem.key == validate_name(key))
        async with self.session_factory.begin() as session:
            deleted = (await session.exec(statement.returning(NamespaceItem.key))).all()
            return len(deleted)

    async def delete_namespace(self, namespace: str) -> bool:
        """Delete a namespace and cascade deletion to all its items.

        Returns:
            True if the namespace existed, otherwise False.
        """
        async with self.session_factory.begin() as session:
            result = await session.exec(
                delete(Namespace)
                .where(Namespace.name == validate_name(namespace))
                .returning(Namespace.name)
            )
            return result.scalar_one_or_none() is not None

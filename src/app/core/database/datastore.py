"""Persistent JSON storage shared by core services and optional modules.

Use DataStore(database) anywhere, or container.datastore in API adapters.
Mutations commit atomically; missing items raise KeyError, including when other
items contain JSON null. Deleting all items leaves the namespace registered.
"""

import json

from pydantic import JsonValue
from sqlalchemy import JSON, ForeignKey, String, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.session import Database


class Namespace(Base):
    """Explicit namespace registration, including empty namespaces."""

    __tablename__ = "datastore_namespaces"
    name: Mapped[str] = mapped_column(String(255), primary_key=True)


class NamespaceItem(Base):
    """A JSON value identified by namespace and key."""

    __tablename__ = "datastore_items"
    namespace: Mapped[str] = mapped_column(
        ForeignKey("datastore_namespaces.name", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[JsonValue] = mapped_column(JSON(none_as_null=False), nullable=False)


def validate_name(value: str) -> str:
    """Keep helper and HTTP identifier constraints consistent without rewriting keys."""
    if not value.strip() or len(value) > 255 or "\x00" in value:
        raise ValueError("Names must contain 1-255 characters and no NUL characters")
    return value


class DataStore:
    """Store JSON values under namespace/key pairs using independent transactions.

    Args:
        database: Shared SQLite or PostgreSQL database; ownership stays with caller.

    Usage:
        Obtain container.datastore in adapters or construct DataStore(database).
        Await set_item() to upsert and get_item() to read. Names and keys must
        contain 1-255 characters, include non-whitespace, and contain no NUL.
    """

    def __init__(self, database: Database) -> None:
        self.database = database
        self._insert = sqlite_insert if database.engine.dialect.name == "sqlite" else pg_insert

    async def register_namespace(self, namespace: str) -> None:
        """Register a namespace idempotently, including when it has no items."""
        async with self.database.transaction() as session:
            await session.execute(self._insert(Namespace).values(
                name=validate_name(namespace)
            ).on_conflict_do_nothing(index_elements=["name"]))

    async def list_namespaces(self) -> list[str]:
        """Return registered namespace names in ascending order, including empty ones."""
        async with self.database.transaction() as session:
            return list(await session.scalars(select(Namespace.name).order_by(Namespace.name)))

    async def get_namespace(self, namespace: str) -> dict[str, JsonValue]:
        """Return all key/value pairs ordered by key.

        Args:
            namespace: Namespace to read; an absent or empty namespace returns {}.
        """
        async with self.database.transaction() as session:
            rows = await session.execute(select(NamespaceItem.key, NamespaceItem.value).where(
                NamespaceItem.namespace == validate_name(namespace)
            ).order_by(NamespaceItem.key))
            return {key: value for key, value in rows}

    async def get_item(self, namespace: str, key: str) -> JsonValue:
        """Return the stored JSON value, including None for JSON null.

        Args:
            namespace: Namespace containing the item.
            key: Item identifier within that namespace.

        Raises:
            KeyError: No item exists for the namespace/key pair.
        """
        async with self.database.transaction() as session:
            item = await session.get(NamespaceItem, (validate_name(namespace), validate_name(key)))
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
        async with self.database.transaction() as session:
            await session.execute(self._insert(Namespace).values(name=namespace)
                                  .on_conflict_do_nothing(index_elements=["name"]))
            statement = self._insert(NamespaceItem).values(
                namespace=namespace, key=key, value=value
            )
            await session.execute(statement.on_conflict_do_update(
                index_elements=["namespace", "key"], set_={"value": statement.excluded.value}
            ))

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
        async with self.database.transaction() as session:
            deleted = await session.scalars(statement.returning(NamespaceItem.key))
            return len(list(deleted))

    async def delete_namespace(self, namespace: str) -> bool:
        """Delete a namespace and cascade deletion to all its items.

        Returns:
            True if the namespace existed, otherwise False.
        """
        async with self.database.transaction() as session:
            result = await session.scalar(delete(Namespace).where(
                Namespace.name == validate_name(namespace)
            ).returning(Namespace.name))
            return result is not None

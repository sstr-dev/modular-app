"""Disposable agent cache ORM models, independent of backend metadata."""

from pydantic import JsonValue
from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, registry

# Separate metadata: the standalone agent never imports backend ORM models.
mapper_registry = registry()


@mapper_registry.mapped
class Namespace:
    __tablename__ = "namespace"
    name: Mapped[str] = mapped_column(String(256), primary_key=True)


@mapper_registry.mapped
class NamespaceItem:
    __tablename__ = "item"
    namespace: Mapped[str] = mapped_column(
        ForeignKey("namespace.name", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(256), primary_key=True)
    value: Mapped[JsonValue] = mapped_column(JSON(none_as_null=False), nullable=False)

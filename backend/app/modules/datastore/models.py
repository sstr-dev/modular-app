"""Persistent shared datastore models."""

from pydantic import JsonValue
from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import mapper_registry


@mapper_registry.mapped
class Namespace:
    """Explicit namespace registration, including empty namespaces."""

    __tablename__ = "datastore_namespace"
    name: Mapped[str] = mapped_column(String(255), primary_key=True)


@mapper_registry.mapped
class NamespaceItem:
    """A JSON value identified by namespace and key."""

    __tablename__ = "datastore_item"
    namespace: Mapped[str] = mapped_column(
        ForeignKey("datastore_namespace.name", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[JsonValue] = mapped_column(JSON(none_as_null=False), nullable=False)

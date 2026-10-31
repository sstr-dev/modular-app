"""Disposable agent cache ORM models, independent of backend metadata."""

from pydantic import JsonValue
from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, registry

# Compatibility imports for existing standalone plugins. New code uses schemas.
from agent.schemas import (
    AgentConfiguration as AgentConfiguration,
)
from agent.schemas import (
    AgentMessage as AgentMessage,
)
from agent.schemas import (
    CommandStatus as CommandStatus,
)
from agent.schemas import (
    DeviceConfig as DeviceConfig,
)
from agent.schemas import (
    MessageType as MessageType,
)
from agent.schemas import (
    PluginInstance as PluginInstance,
)
from agent.schemas import (
    StrictModel as StrictModel,
)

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

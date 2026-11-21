from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.event_bus import EventScope
from app.modules.datastore.service import DataStore
from app.modules.plugins.schemas import PluginManifest


class PluginConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _job_rules_unavailable(_event: str) -> None:
    """Without job rules in this process, binding is a no-op."""


@dataclass(frozen=True)
class PluginContext:
    id: str
    datastore: DataStore
    session_factory: async_sessionmaker[AsyncSession]
    events: EventScope
    # Make a registered event selectable for event rules; released on stop.
    bind_job_rules: Callable[[str], None] = field(default=_job_rules_unavailable)

    @property
    def namespace(self) -> str:
        return f"plugin.{self.id}"


class Plugin(ABC):
    """One instance per API process. Hooks must be async and stop must be retryable.

    Routers are registered when discovered, even while disabled.
    The manager gates requests and owns start/stop. Use Celery for durable jobs.
    """

    manifest: ClassVar[PluginManifest]
    config_model: ClassVar[type[BaseModel]] = PluginConfig
    router: ClassVar[APIRouter | None] = None
    tasks: ClassVar[tuple[Callable[..., Any], ...]] = ()

    @abstractmethod
    async def start(self, context: PluginContext, config: BaseModel) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...


def public_endpoint[F: Callable[..., Any]](endpoint: F) -> F:
    """Explicitly allow anonymous access; apply below the router decorator."""
    setattr(endpoint, "__plugin_public__", True)  # noqa: B010
    return endpoint


def route_prefix(
    prefix: str,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Override the plugin prefix for one endpoint, relative to the API root."""
    if prefix and (
        not prefix.startswith("/")
        or prefix.endswith("/")
        or any(part in {"", ".", ".."} for part in prefix[1:].split("/"))
        or any(character in prefix for character in "?#{}\\")
        or any(character.isspace() for character in prefix)
    ):
        raise ValueError(
            "Route prefix must be empty or an absolute path without trailing slash"
        )

    def decorate(endpoint: Callable[..., Any]) -> Callable[..., Any]:
        setattr(endpoint, "__plugin_prefix__", prefix)  # noqa: B010
        return endpoint

    return decorate

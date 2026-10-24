from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.datastore.service import DataStore
from app.modules.plugins.schemas import PluginManifest


class PluginConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class PluginContext:
    id: str
    datastore: DataStore
    session_factory: async_sessionmaker[AsyncSession]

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

    @abstractmethod
    async def start(self, context: PluginContext, config: BaseModel) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

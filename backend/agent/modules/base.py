"""Contracts shared by independently configured agent modules."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, JsonValue

from agent.database import CacheNamespace
from agent.schemas import PluginInstance
from agent.transfers import TransferManager

Payload = dict[str, JsonValue]
Emitter = Callable[[str, str, Payload], Awaitable[None]]


@dataclass(frozen=True)
class ModuleContext:
    instance: PluginInstance | None
    cache: CacheNamespace
    logger: logging.LoggerAdapter
    transfers: TransferManager | None = None


class AgentModule(Protocol):
    async def run(self, emit: Emitter) -> None: ...
    async def execute(self, topic: str, payload: Payload) -> Payload: ...


@dataclass(frozen=True)
class ModuleDefinition:
    config_model: type[BaseModel]
    actions: frozenset[str]
    factory: Callable[[ModuleContext, dict[str, Any]], AgentModule]

    def build(self, context: ModuleContext) -> AgentModule:
        options = self.config_model.model_validate(
            context.instance.config if context.instance else {}
        )
        return self.factory(context, options.model_dump())

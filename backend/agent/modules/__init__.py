"""Explicit registry; only configured instances are started."""

from agent.modules.base import (
    AgentModule,
    Emitter,
    ModuleContext,
    ModuleDefinition,
    Payload,
)
from agent.modules.example import ExampleConfig, ExampleModule
from agent.modules.moonraker import MoonrakerConfig, MoonrakerModule
from agent.modules.system import SystemConfig, SystemModule

__all__ = [
    "AgentModule",
    "Emitter",
    "ModuleContext",
    "ModuleDefinition",
    "Payload",
    "builtin_modules",
]


def builtin_modules() -> dict[str, ModuleDefinition]:
    return {
        "moonraker": ModuleDefinition(
            MoonrakerConfig,
            frozenset({"moonraker.info", "moonraker.history"}),
            MoonrakerModule,
        ),
        "system": ModuleDefinition(
            SystemConfig, frozenset({"system.ping", "system.info"}), SystemModule
        ),
        "example": ModuleDefinition(
            ExampleConfig, frozenset({"example.echo"}), ExampleModule
        ),
    }

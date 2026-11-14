"""Explicit registry; only configured instances are started."""

from agent.modules.base import (
    AgentModule,
    Emitter,
    ModuleContext,
    ModuleDefinition,
    Payload,
)
from agent.modules.example import ExampleConfig, ExampleModule
from agent.modules.http_printer import actions as http_actions
from agent.modules.moonraker import (
    CONTROL_ACTIONS,
    FILE_ACTIONS,
    MOTION_ACTIONS,
    MoonrakerConfig,
    MoonrakerModule,
)
from agent.modules.nfc import ACTIONS as NFC_ACTIONS
from agent.modules.nfc import NfcConfig, NfcModule
from agent.modules.octoprint import OctoPrintConfig, OctoPrintModule
from agent.modules.prusalink import PrusaLinkConfig, PrusaLinkModule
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
            frozenset({"moonraker.info", "moonraker.history"})
            | CONTROL_ACTIONS
            | FILE_ACTIONS
            | MOTION_ACTIONS,
            MoonrakerModule,
        ),
        "octoprint": ModuleDefinition(
            OctoPrintConfig, http_actions("octoprint", motion=True), OctoPrintModule
        ),
        "prusalink": ModuleDefinition(
            PrusaLinkConfig, http_actions("prusalink"), PrusaLinkModule
        ),
        "nfc": ModuleDefinition(NfcConfig, NFC_ACTIONS, NfcModule),
        "system": ModuleDefinition(
            SystemConfig, frozenset({"system.ping", "system.info"}), SystemModule
        ),
        "example": ModuleDefinition(
            ExampleConfig, frozenset({"example.echo"}), ExampleModule
        ),
    }

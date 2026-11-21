"""Built-in system information; periodic status stays out of SQLite."""

import asyncio
import platform
import time
from datetime import UTC, datetime
from typing import Any

from pydantic import Field

from agent.modules.base import Emitter, ModuleContext, Payload
from agent.schemas import StrictModel
from agent.version import agent_version


class SystemConfig(StrictModel):
    report_interval: int = Field(default=30, ge=5, le=3600)
    label: str = Field(default="", max_length=128)


class SystemModule:
    def __init__(self, context: ModuleContext, options: dict[str, Any]):
        self.context = context
        self.config = SystemConfig.model_validate(options)
        self.started = time.monotonic()

    def info(self) -> Payload:
        return {
            "agent_version": agent_version(),
            "uptime_seconds": round(time.monotonic() - self.started),
            "python_version": platform.python_version(),
            "platform": platform.system(),
            "label": self.config.label,
        }

    async def run(self, emit: Emitter) -> None:
        self.context.logger.info("Module started")
        try:
            while True:
                payload = self.info()
                await emit("telemetry", "system.status", payload)
                await asyncio.sleep(self.config.report_interval)
        finally:
            self.context.logger.info("Module stopped")

    async def execute(self, topic: str, payload: Payload) -> Payload:  # noqa: ARG002
        if topic == "system.ping":
            return {"pong": True, "at": datetime.now(UTC).isoformat()}
        if topic == "system.info":
            return self.info()
        raise ValueError("Unsupported system action")

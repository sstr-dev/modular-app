"""Example module: instance configuration, telemetry and an allowed command."""

import asyncio
from typing import Any

from pydantic import Field

from agent.modules.base import Emitter, ModuleContext, Payload
from agent.schemas import StrictModel


class ExampleConfig(StrictModel):
    label: str = Field(default="Example", max_length=128)
    report_interval: int = Field(default=60, ge=5, le=3600)


class ExampleModule:
    def __init__(self, context: ModuleContext, options: dict[str, Any]):
        self.context = context
        self.config = ExampleConfig.model_validate(options)

    async def run(self, emit: Emitter) -> None:
        self.context.logger.info("Example module started")
        try:
            while True:
                await emit("telemetry", "example.status", {"label": self.config.label})
                await asyncio.sleep(self.config.report_interval)
        finally:
            # Close module-owned connections here when adding a real adapter.
            self.context.logger.info("Example module stopped")

    async def execute(self, topic: str, payload: Payload) -> Payload:
        if topic != "example.echo":
            raise ValueError("Unsupported example action")
        return {"label": self.config.label, "echo": payload}

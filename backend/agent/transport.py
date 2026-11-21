"""WebSocket I/O and task composition; protocol handling lives in processor."""

import asyncio
import json

from agent.commands import CommandProcessor
from agent.config import AgentSettings
from agent.database import CacheNamespace
from agent.module_manager import ModuleManager
from agent.processor import MessageProcessor
from agent.schemas import decode_backend_message
from agent.version import agent_version


class AgentTransport:
    def __init__(
        self,
        socket,
        modules: ModuleManager,
        commands: CommandProcessor,
        config_cache: CacheNamespace,
        settings: AgentSettings,
    ):
        self.socket, self.modules, self.settings = socket, modules, settings
        self.processor = MessageProcessor(modules, commands, config_cache, settings)

    async def sender(self) -> None:
        while True:
            message = await self.processor.outgoing.get()
            raw = json.dumps(message, ensure_ascii=False)
            if len(raw.encode()) > self.settings.max_message_bytes:
                raise ValueError("Message exceeds configured size limit")
            self.processor.track_message(message)
            await asyncio.wait_for(
                self.socket.send(raw), self.settings.send_timeout_seconds
            )
            await asyncio.sleep(0.125)

    async def run(self) -> None:
        self.modules.emit = self.processor.publish
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self.sender())
                group.create_task(self.processor.heartbeat())
                group.create_task(self.processor.refresh_session())
                group.create_task(self.processor.results())
                await self.processor.enqueue(
                    "hello",
                    capabilities={
                        key: sorted(module.actions)
                        for key, module in self.modules.registry.items()
                    },
                    payload={"agent_version": agent_version()},
                )
                while True:
                    message = decode_backend_message(
                        await self.socket.recv(), self.settings.max_message_bytes
                    )
                    await self.processor.process(message, group)
        finally:
            self.modules.emit = None

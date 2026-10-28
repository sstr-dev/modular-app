"""Socket-scoped protocol handling; commands and modules outlive reconnects."""

import asyncio
import json
import logging
import uuid

from pydantic import ValidationError

from agent.commands import CommandProcessor
from agent.config import AgentSettings
from agent.database import CacheNamespace
from agent.models import AgentConfiguration, AgentMessage, MessageType
from agent.module_manager import ModuleManager

logger = logging.getLogger("agent.transport")


class AgentTransport:
    def __init__(
        self,
        socket,
        modules: ModuleManager,
        commands: CommandProcessor,
        config_cache: CacheNamespace,
        settings: AgentSettings,
    ):
        self.socket, self.modules, self.commands = socket, modules, commands
        self.config_cache, self.settings = config_cache, settings
        self.outgoing: asyncio.Queue[dict] = asyncio.Queue(maxsize=128)
        self.pending_results: dict[uuid.UUID, str] = {}
        self.ready = False

    def message(self, kind: MessageType, **data) -> dict:
        return AgentMessage.model_validate(
            {"version": 1, "id": uuid.uuid4(), "type": kind, **data},
            context={"max_message_bytes": self.settings.max_message_bytes},
        ).model_dump(mode="json", exclude_none=True)

    async def enqueue(self, kind: MessageType, **data) -> None:
        await self.outgoing.put(self.message(kind, **data))

    async def publish(self, kind: MessageType, **data) -> None:
        # Best-effort module data must not stall transfers during backpressure.
        message = self.message(kind, **data)
        try:
            self.outgoing.put_nowait(message)
        except asyncio.QueueFull:
            pass

    async def sender(self) -> None:
        while True:
            message = await self.outgoing.get()
            raw = json.dumps(message, ensure_ascii=False)
            if len(raw.encode()) > self.settings.max_message_bytes:
                raise ValueError("Message exceeds configured size limit")
            await asyncio.wait_for(
                self.socket.send(raw), self.settings.send_timeout_seconds
            )
            await asyncio.sleep(0.125)

    async def heartbeat(self) -> None:
        while True:
            if self.ready and not self.modules.configured:
                raise ValueError("Module lifecycle failed")
            await self.enqueue("heartbeat")
            await asyncio.sleep(self.modules.configuration.heartbeat_seconds)

    async def results(self) -> None:
        while True:
            for command_id, cached in tuple(self.commands.results.items()):
                response = cached.get("response")
                if not cached["pending"] or not isinstance(response, dict):
                    continue
                reply_id = uuid.UUID(response["id"])
                if reply_id not in self.pending_results:
                    self.pending_results[reply_id] = command_id
                    await self.outgoing.put(response)
            await asyncio.sleep(0.25)

    async def configure(self, message: dict) -> None:
        revision = message.get("revision")
        if not isinstance(revision, int) or revision < 1:
            raise ValueError("Invalid configuration revision")
        try:
            configuration = AgentConfiguration.model_validate(message["configuration"])
            if (
                not self.modules.configured
                or configuration != self.modules.configuration
            ):
                # Keep reading ACKs/heartbeats while old actions finish. Reconnect
                # cancellation only cancels this waiter, never the actions.
                await self.commands.wait_idle()
                await self.modules.wait_transfers()
                instances = self.modules.build_modules(configuration)
                await self.modules.apply(
                    configuration, instances, revision, self.config_cache
                )
        except ValidationError, ValueError, KeyError:
            logger.warning("Configuration rejected", extra={"revision": revision})
            await self.enqueue("config.rejected", revision=revision)
            return
        self.ready = True
        logger.info("Configuration applied", extra={"revision": revision})
        await self.enqueue("config.applied", revision=revision)

    async def run(self) -> None:
        self.modules.emit = self.publish
        config_task: asyncio.Task | None = None
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self.sender())
                group.create_task(self.heartbeat())
                group.create_task(self.results())
                await self.enqueue(
                    "hello",
                    capabilities={
                        key: sorted(module.actions)
                        for key, module in self.modules.registry.items()
                    },
                )
                while True:
                    raw = await self.socket.recv()
                    if (
                        not isinstance(raw, str)
                        or len(raw.encode()) > self.settings.max_message_bytes
                    ):
                        raise ValueError("Invalid text message size")
                    message = json.loads(raw)
                    if not isinstance(message, dict) or message.get("version") != 1:
                        raise ValueError("Unsupported protocol")
                    kind = message.get("type")
                    if kind == "ack":
                        command_id = self.pending_results.pop(
                            uuid.UUID(message["reply_to"]), None
                        )
                        if command_id and (
                            cached := self.commands.results.get(command_id)
                        ):
                            cached["pending"] = False
                        if message.get("accepted") is False:
                            logger.warning("Backend rejected a message")
                    elif kind == "config":
                        self.ready = False
                        if config_task:
                            config_task.cancel()
                            await asyncio.gather(config_task, return_exceptions=True)
                        config_task = group.create_task(self.configure(message))
                    elif kind == "command":
                        if not self.ready:
                            raise ValueError(
                                "Command received before configuration was applied"
                            )
                        self.commands.submit(message)
                    else:
                        raise ValueError("Unsupported backend message")
        finally:
            self.modules.emit = None

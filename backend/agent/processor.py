"""Socket-independent message dispatch and session-scoped protocol state."""

import asyncio
import logging
import uuid
from collections import OrderedDict
from typing import Any

from pydantic import ValidationError

from agent.commands import CommandProcessor
from agent.config import AgentSettings
from agent.database import CacheNamespace
from agent.module_manager import ModuleManager
from agent.schemas import (
    Acknowledgement,
    AgentConfiguration,
    AgentMessage,
    BackendMessage,
    CommandMessage,
    ConfigurationMessage,
    MessageType,
)

logger = logging.getLogger("agent.processor")


class MessageProcessor:
    MAX_PENDING_MESSAGES = 256

    def __init__(
        self,
        modules: ModuleManager,
        commands: CommandProcessor,
        config_cache: CacheNamespace,
        settings: AgentSettings,
    ):
        self.modules, self.commands = modules, commands
        self.config_cache, self.settings = config_cache, settings
        self.outgoing: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)
        self.pending_messages: OrderedDict[uuid.UUID, dict[str, str | int]] = (
            OrderedDict()
        )
        self.pending_results: dict[uuid.UUID, str] = {}
        self.refresh_id: uuid.UUID | None = None
        self.refresh_confirmed = asyncio.Event()
        self.ready = False
        self.config_task: asyncio.Task | None = None

    def message(self, kind: MessageType, **data) -> dict[str, Any]:
        return AgentMessage.model_validate(
            {"version": 1, "id": uuid.uuid4(), "type": kind, **data},
            context={"max_message_bytes": self.settings.max_message_bytes},
        ).model_dump(mode="json", exclude_none=True)

    def track_message(self, message: dict[str, Any]) -> None:
        metadata = {"message_type": message["type"]}
        for field in ("topic", "revision"):
            if message.get(field) is not None:
                metadata[field] = message[field]
        message_id = uuid.UUID(message["id"])
        self.pending_messages[message_id] = metadata
        self.pending_messages.move_to_end(message_id)
        if len(self.pending_messages) > self.MAX_PENDING_MESSAGES:
            self.pending_messages.popitem(last=False)

    async def enqueue(self, kind: MessageType, **data) -> None:
        await self.outgoing.put(self.message(kind, **data))

    async def publish(self, kind: MessageType, **data) -> None:
        # Best-effort module data must not stall transfers during backpressure.
        message = self.message(kind, **data)
        try:
            self.outgoing.put_nowait(message)
        except asyncio.QueueFull:
            pass

    async def heartbeat(self) -> None:
        while True:
            if self.ready and not self.modules.configured:
                raise ValueError("Module lifecycle failed")
            await self.enqueue("heartbeat")
            await asyncio.sleep(self.modules.configuration.heartbeat_seconds)

    async def refresh_session(self, interval: float = 720, timeout: float = 30) -> None:
        while True:
            await asyncio.sleep(interval)
            message = self.message("session.refresh")
            self.refresh_id = uuid.UUID(message["id"])
            self.refresh_confirmed.clear()
            try:
                async with asyncio.timeout(timeout):
                    await self.outgoing.put(message)
                    await self.refresh_confirmed.wait()
            finally:
                self.refresh_id = None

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

    async def configure(self, message: ConfigurationMessage) -> None:
        revision = message.revision
        try:
            configuration = AgentConfiguration.model_validate(message.configuration)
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

    async def process(self, message: BackendMessage, tasks: asyncio.TaskGroup) -> None:
        if isinstance(message, Acknowledgement):
            metadata = self.pending_messages.pop(message.reply_to, {})
            if not message.accepted:
                logger.warning("Backend rejected a message", extra=metadata)
            if message.reply_to == self.refresh_id:
                if not message.accepted:
                    raise ValueError("Session refresh rejected")
                self.refresh_confirmed.set()
            command_id = self.pending_results.pop(message.reply_to, None)
            if command_id and (cached := self.commands.results.get(command_id)):
                cached["pending"] = False
        elif isinstance(message, ConfigurationMessage):
            self.ready = False
            if self.config_task:
                self.config_task.cancel()
                await asyncio.gather(self.config_task, return_exceptions=True)
            self.config_task = tasks.create_task(self.configure(message))
        elif isinstance(message, CommandMessage):
            if not self.ready:
                raise ValueError("Command received before configuration was applied")
            self.commands.submit(message)
        else:
            raise ValueError("Unsupported backend message")

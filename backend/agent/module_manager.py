"""Module registration, configuration and task lifecycle."""

import asyncio
import logging
import uuid
from pathlib import Path

from agent.database import Cache, CacheNamespace
from agent.modules import AgentModule, ModuleContext, ModuleDefinition, builtin_modules
from agent.schemas import AgentConfiguration
from agent.transfers import TransferManager

logger = logging.getLogger("agent.modules")


class ModuleManager:
    def __init__(
        self,
        cache: Cache,
        modules: dict[str, ModuleDefinition] | None = None,
        *,
        transfer_directory: Path = Path(".agent/transfers"),
        transfer_chunk_bytes: int = 1024 * 1024,
    ):
        """Initialize the module manager with a cache and optional"""
        self.cache = cache
        self.transfer_directory = transfer_directory
        self.transfer_chunk_bytes = transfer_chunk_bytes
        self.transfers: dict[uuid.UUID | None, TransferManager] = {}
        self.emit = None
        self.tasks: list[asyncio.Task] = []
        self.registry = builtin_modules()
        if self.registry.keys() & (modules or {}).keys():
            raise ValueError("Duplicate module registration")
        self.registry.update(modules or {})
        self.configuration = AgentConfiguration()
        self.configured = False
        self.instances: dict[uuid.UUID | None, AgentModule] = {}
        self.scope = ""

    def build_modules(
        self, configuration: AgentConfiguration
    ) -> dict[uuid.UUID | None, AgentModule]:
        """Build a dictionary of modules based on the configuration."""
        requested = configuration.module_instances()
        if not set(configuration.plugins) <= self.registry.keys():
            raise ValueError("Module not installed")
        if not set(configuration.allowed_actions) <= self.registry["system"].actions:
            raise ValueError("Unsupported agent action")
        result = {}
        for instance in [None, *requested]:
            plugin = instance.plugin if instance else "system"
            definition = self.registry.get(plugin)
            if definition is None:
                raise ValueError("Module not installed")
            if instance and (
                not set(instance.allowed_actions) <= definition.actions
                or any(
                    not action.startswith(plugin + ".")
                    for action in instance.allowed_actions
                )
            ):
                raise ValueError("Unsupported module action")
            identity = instance.id if instance else None
            if identity not in self.transfers:
                self.transfers[identity] = TransferManager(
                    self.transfer_directory / self.scope / str(identity),
                    chunk_bytes=self.transfer_chunk_bytes,
                )
            context = ModuleContext(
                instance,
                self.cache.namespace(self.scope + ":module:" + str(identity)),
                logging.LoggerAdapter(
                    logger, {"plugin": plugin, "instance_id": identity or "system"}
                ),
                self.transfers[identity],
            )
            # Factories validate configuration and construct objects; resource I/O belongs in run().
            result[identity] = definition.build(context)
        return result

    async def apply(
        self,
        configuration: AgentConfiguration,
        instances: dict[uuid.UUID | None, AgentModule],
        revision: int,
        config_cache: CacheNamespace,
    ) -> None:
        """Apply a new configuration to the agent."""
        self.configured = False
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.configuration, self.instances = configuration, instances
        await config_cache.put(
            "applied",
            {
                "revision": revision,
                "configuration": configuration.model_dump(mode="json"),
            },
        )
        plugins = {
            instance.id: instance.plugin
            for instance in configuration.module_instances()
        }
        self.tasks = [
            asyncio.create_task(
                module.run(self.emitter(identity, plugins.get(identity, "system")))
            )
            for identity, module in instances.items()
        ]

        for task in self.tasks:
            task.add_done_callback(self._finished)
        self.configured = True

    def _finished(self, task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception() is not None:
            self.configured = False
            logger.warning("Module task failed (%s)", type(task.exception()).__name__)

    def emitter(self, identity, plugin):
        """Emits events from a module to the application event bus."""

        async def emit(kind, topic, payload):
            if kind not in {"telemetry", "event"} or not topic.startswith(plugin + "."):
                raise ValueError("Module emitted an invalid event")
            if self.emit is not None:
                await self.emit(kind, topic=topic, payload=payload, device_id=identity)

        return emit

    async def wait_transfers(self) -> None:
        tasks = [
            record.task
            for manager in self.transfers.values()
            for record in manager.records.values()
            if record.task and not record.task.done()
        ]
        if tasks:
            await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))

    async def close(self) -> None:
        self.emit = None
        for manager in self.transfers.values():
            await manager.close()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks.clear()
        self.configured = False

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, JsonValue, ValidationError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus, EventScope
from app.core.exceptions import DomainError
from app.modules.datastore.service import DataStore
from app.modules.plugins import loader
from app.modules.plugins.base import Plugin, PluginContext
from app.modules.plugins.models import PluginSettings
from app.modules.plugins.schemas import PluginManifest, PluginPublic

logger = logging.getLogger(__name__)


@dataclass
class Runtime:
    instance: Plugin | None = None
    events: EventScope | None = None
    rule_bindings: list[Callable[[], None]] = field(default_factory=list)
    attempted: str | None = None
    error: str | None = None


class PluginManager:
    """Persist desired state and reconcile it independently in each API process."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        plugins: tuple[type[Plugin], ...],
        *,
        interval: float = 5,
        hook_timeout: float = 10,
        plugins_dir: Path | None = None,
        dev_dir: Path | None = None,
        routes_changed: Callable[[tuple[type[Plugin], ...]], None] | None = None,
    ):
        self.events = EventBus()
        self.definitions = {plugin.manifest.id: plugin for plugin in plugins}
        if len(self.definitions) != len(plugins):
            raise ValueError("Duplicate plugin IDs")
        self.builtin_ids = set(self.definitions)
        self.plugins_dir = plugins_dir
        # Development only: plugins edited in place (e.g. a plugin repository);
        # never written to, and they win over an installed package of that ID.
        self.dev_dir = dev_dir
        self.dev_ids: set[str] = set()
        self.routes_changed = routes_changed
        self.fingerprints: dict[str, str] = {}
        self.discovery_errors: dict[str, str] = {}
        self.discovery_lock = asyncio.Lock()
        self.session_factory = session_factory
        self.store = DataStore(session_factory)
        self.runtime = {key: Runtime() for key in self.definitions}
        self.lock = asyncio.Lock()
        self.interval = interval
        self.hook_timeout = hook_timeout
        self.task: asyncio.Task[None] | None = None
        # Set by the API: binds an event to job rules, returns the release callable.
        self.job_rules: Callable[[str], Callable[[], None]] | None = None

    def definition(self, plugin_id: str) -> type[Plugin]:
        if plugin_id not in self.definitions:
            raise DomainError(status_code=404, detail="Plugin not installed")
        return self.definitions[plugin_id]

    async def desired(self, plugin_id: str) -> tuple[bool, dict[str, JsonValue], bool]:
        self.definition(plugin_id)
        async with self.session_factory() as session:
            record = await session.get(PluginSettings, plugin_id)
            if record is None:
                return False, {}, False
            if not isinstance(record.config, dict):
                raise DomainError(
                    status_code=422,
                    detail="Invalid saved plugin configuration; save a valid configuration",
                )
            return record.enabled, record.config, record.show_in_nav

    async def _save(
        self,
        plugin_id: str,
        enabled: bool | None,
        config: dict[str, JsonValue] | None,
        show_in_nav: bool | None,
    ) -> tuple[bool, dict[str, JsonValue], bool]:
        self.definition(plugin_id)
        async with self.session_factory.begin() as session:
            dialect = session.get_bind().dialect.name
            insert = sqlite_insert if dialect == "sqlite" else pg_insert
            now = get_datetime_utc()
            # Insert first to serialize concurrent first-time writes on both databases.
            await session.exec(
                insert(PluginSettings)
                .values(
                    id=plugin_id,
                    enabled=False,
                    show_in_nav=False,
                    config={},
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )
            record = await session.get(PluginSettings, plugin_id, with_for_update=True)
            assert record is not None
            next_nav = record.show_in_nav if show_in_nav is None else show_in_nav
            next_enabled = record.enabled if enabled is None else enabled
            next_config = record.config if config is None else config
            if not isinstance(next_config, dict):
                if enabled is False:
                    next_config = {}
                else:
                    raise DomainError(
                        status_code=422,
                        detail="Invalid saved plugin configuration; save a valid configuration",
                    )
            if config is not None or next_enabled:
                self.validate_config(plugin_id, next_config)
            if (
                record.enabled != next_enabled
                or record.config != next_config
                or record.show_in_nav != next_nav
            ):
                record.show_in_nav = next_nav
                record.enabled = next_enabled
                record.config = next_config
                record.updated_at = now
                session.add(record)
        return next_enabled, next_config, next_nav

    def validate_config(
        self, plugin_id: str, config: dict[str, JsonValue]
    ) -> BaseModel:
        try:
            json.dumps(config, allow_nan=False)
            return self.definition(plugin_id).config_model.model_validate(config)
        except (ValidationError, ValueError, TypeError) as exc:
            raise DomainError(
                status_code=422,
                detail="Invalid plugin configuration; check the configuration schema",
            ) from exc

    async def _stop(self, plugin_id: str) -> bool:
        runtime = self.runtime[plugin_id]
        if runtime.events is not None:
            runtime.events.close()
            runtime.events = None
        while runtime.rule_bindings:
            runtime.rule_bindings.pop()()
        if runtime.instance is None:
            return True
        try:
            await asyncio.wait_for(runtime.instance.stop(), self.hook_timeout)
        except Exception:
            logger.exception("Plugin %s failed to stop", plugin_id)
            runtime.error = "Plugin could not stop. Check backend logs and retry."
            return False
        runtime.instance = None
        return True

    async def _apply(
        self,
        plugin_id: str,
        enabled: bool,
        config: dict[str, JsonValue],
        *,
        retry: bool = False,
    ) -> None:
        runtime = self.runtime[plugin_id]
        fingerprint = json.dumps([enabled, config], sort_keys=True)
        if runtime.attempted == fingerprint and not retry:
            return
        runtime.attempted = fingerprint
        runtime.error = None
        if not await self._stop(plugin_id):
            return
        if not enabled:
            return
        try:
            validated = self.validate_config(plugin_id, config)
            runtime.instance = self.definition(plugin_id)()
            scope = runtime.events = self.events.scope()

            def bind_job_rules(event: str) -> None:
                if runtime.events is not scope:
                    raise RuntimeError("Plugin context is closed")
                if self.job_rules is not None:
                    runtime.rule_bindings.append(self.job_rules(event))

            context = PluginContext(
                plugin_id,
                self.store,
                self.session_factory,
                scope,
                bind_job_rules=bind_job_rules,
            )
            await self.store.register_namespace(context.namespace)
            await asyncio.wait_for(
                runtime.instance.start(context, validated), self.hook_timeout
            )
        except Exception:
            logger.exception("Plugin %s failed to start", plugin_id)
            await self._stop(plugin_id)
            runtime.error = (
                runtime.error or "Plugin could not start. Check backend logs and retry."
            )

    def _public(
        self,
        plugin_id: str,
        enabled: bool,
        config: dict[str, JsonValue],
        show_in_nav: bool = False,
    ) -> PluginPublic:
        plugin = self.definition(plugin_id)
        runtime = self.runtime[plugin_id]
        return PluginPublic(
            **plugin.manifest.model_dump(),
            enabled=enabled,
            show_in_nav=show_in_nav,
            config=config,
            config_schema=plugin.config_model.model_json_schema(),
            source="builtin"
            if plugin_id in self.builtin_ids
            else "development"
            if plugin_id in self.dev_ids
            else "installed",
            error=runtime.error,
            status="error"
            if runtime.error
            else "running"
            if runtime.instance
            else "disabled",
        )

    async def inspect(self, plugin_id: str) -> PluginPublic:
        self.definition(plugin_id)
        async with self.lock:
            try:
                enabled, config, show_in_nav = await self.desired(plugin_id)
            except DomainError as exc:
                await self._stop(plugin_id)
                self.runtime[plugin_id].attempted = None
                self.runtime[plugin_id].error = exc.detail
                return self._public(plugin_id, False, {})
            await self._apply(plugin_id, enabled, config)
            return self._public(plugin_id, enabled, config, show_in_nav)

    async def _discover(
        self,
    ) -> tuple[dict[str, tuple[str, Path, PluginManifest]], dict[str, str]]:
        found: dict[str, tuple[str, Path, PluginManifest]] = {}
        errors: dict[str, str] = {}
        if self.plugins_dir is not None:
            found, errors = await run_in_threadpool(loader.discover, self.plugins_dir)
        self.dev_ids = set()
        if self.dev_dir is not None:
            dev_found, dev_errors = await run_in_threadpool(
                loader.discover, self.dev_dir
            )
            errors.update(dev_errors)
            for key, entry in dev_found.items():
                if key in found:
                    logger.info("Development plugin %s replaces the installed one", key)
                found[key] = entry
            self.dev_ids = set(dev_found) - self.builtin_ids
        return found, errors

    async def refresh(self) -> None:
        if self.plugins_dir is None and self.dev_dir is None:
            return
        async with self.discovery_lock:
            found, errors = await self._discover()
            async with self.lock:
                self.discovery_errors = {
                    key: value
                    for key, value in self.discovery_errors.items()
                    if key in found
                }
                self.discovery_errors.update(errors)
                changed = False
                for key in set(self.fingerprints) - found.keys():
                    if key in self.runtime and not await self._stop(key):
                        continue
                    previous = self.definitions.pop(key, None)
                    if previous is not None:
                        loader.unload(previous)
                    self.runtime.pop(key, None)
                    self.fingerprints.pop(key, None)
                    changed = True
                for key, (fingerprint, folder, manifest) in found.items():
                    if key in self.builtin_ids:
                        self.discovery_errors[key] = (
                            "Plugin ID belongs to a built-in plugin"
                        )
                        continue
                    if self.fingerprints.get(key) == fingerprint:
                        continue
                    try:
                        definition = await run_in_threadpool(
                            loader.load, folder, manifest, fingerprint
                        )
                    except Exception:
                        logger.exception("Unable to load plugin %s", key)
                        self.discovery_errors[key] = (
                            "Plugin could not load. Check backend logs."
                        )
                        self.fingerprints[key] = fingerprint
                        continue
                    if key in self.runtime and not await self._stop(key):
                        continue
                    previous = self.definitions.get(key)
                    if previous is not None:
                        loader.unload(previous)
                    self.definitions[key] = definition
                    self.runtime[key] = Runtime()
                    self.fingerprints[key] = fingerprint
                    self.discovery_errors.pop(key, None)
                    changed = True
                if changed and self.routes_changed:
                    self.routes_changed(
                        tuple(
                            plugin
                            for key, plugin in self.definitions.items()
                            if key not in self.builtin_ids
                        )
                    )

    async def install(
        self, archive: bytes, expected: tuple[str, str] | None = None
    ) -> list[PluginPublic]:
        if self.plugins_dir is None:
            raise DomainError(
                status_code=409, detail="User plugin directory is not configured"
            )
        await run_in_threadpool(
            loader.install,
            self.plugins_dir,
            archive,
            self.builtin_ids | self.dev_ids,
            expected,
        )
        return await self.list_plugins()

    async def list_plugins(self) -> list[PluginPublic]:
        await self.refresh()
        return [await self.inspect(key) for key in sorted(self.definitions)]

    async def update(
        self,
        plugin_id: str,
        *,
        enabled: bool | None = None,
        config: dict[str, JsonValue] | None = None,
        show_in_nav: bool | None = None,
    ) -> PluginPublic:
        async with self.lock:
            next_enabled, next_config, next_nav = await self._save(
                plugin_id, enabled, config, show_in_nav
            )
            await self._apply(
                plugin_id,
                next_enabled,
                next_config,
                retry=self.runtime[plugin_id].error is not None
                and (enabled is not None or config is not None),
            )
            return self._public(plugin_id, next_enabled, next_config, next_nav)

    async def start(self) -> None:
        if self.task is not None:
            return
        await self.list_plugins()
        if self.definitions or self.plugins_dir is not None or self.dev_dir:
            self.task = asyncio.create_task(self._watch(), name="plugin-manager")

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.refresh()
            except Exception:
                logger.exception("Unable to discover user plugins")
            for plugin_id in tuple(self.definitions):
                try:
                    await self.inspect(plugin_id)
                except Exception:
                    logger.exception("Unable to reconcile plugin %s", plugin_id)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None
        async with self.lock:
            for plugin_id in reversed(self.definitions):
                await self._stop(plugin_id)
                self.runtime[plugin_id].attempted = None

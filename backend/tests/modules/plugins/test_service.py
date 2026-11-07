import asyncio

import pytest

from app.core.exceptions import DomainError
from app.modules.plugins.models import PluginSettings
from app.modules.plugins.service import PluginManager

pytestmark = pytest.mark.anyio


async def test_lifecycle_persists_config_and_retains_data(manager, plugin_type):
    assert (await manager.inspect("example")).status == "disabled"
    await manager.update("example", config={"message": "shared"})
    assert plugin_type.starts == 0
    state = await manager.update("example", enabled=True)
    assert state.status == "running"
    assert await manager.store.get_item("plugin.example", "message") == "shared"
    await manager.update("example", enabled=True)
    assert plugin_type.starts == 1
    await manager.update("example", config={"message": "changed"})
    assert (plugin_type.starts, plugin_type.stops) == (2, 1)
    state = await manager.update("example", enabled=False)
    assert not state.enabled and state.status == "disabled"
    assert await manager.store.get_item("plugin.example", "message") == "changed"
    assert (await manager.inspect("example")).config == {"message": "changed"}


async def test_invalid_configuration_does_not_replace_working_instance(
    manager, plugin_type
):
    await manager.update("example", enabled=True)
    for config in ({"message": ""}, {"unknown": True}, {"message": float("nan")}):
        with pytest.raises(DomainError) as error:
            await manager.update("example", config=config)
        assert error.value.status_code == 422
    assert (await manager.inspect("example")).status == "running"
    assert plugin_type.starts == 1 and plugin_type.stops == 0


async def test_failed_start_cleanup_and_explicit_retry(manager, plugin_type):
    plugin_type.fail_start = True
    state = await manager.update("example", enabled=True)
    assert state.enabled and state.status == "error"
    assert "private diagnostic" not in state.error
    assert plugin_type.stops == 1
    await manager.inspect("example")
    assert plugin_type.starts == 1
    plugin_type.fail_start = False
    assert (await manager.update("example", enabled=True)).status == "running"


async def test_failed_stop_keeps_instance_until_cleanup_succeeds(manager, plugin_type):
    await manager.update("example", enabled=True)
    plugin_type.fail_stop = True
    state = await manager.update("example", enabled=False)
    assert not state.enabled and state.status == "error"
    assert manager.runtime["example"].instance is not None
    assert (await manager.update("example", enabled=True)).status == "error"
    assert plugin_type.starts == 1
    plugin_type.fail_stop = False
    assert (await manager.update("example", enabled=False)).status == "disabled"
    assert manager.runtime["example"].instance is None


async def test_restart_restores_enabled_state_and_shutdown_cleans_up(
    manager, plugin_type
):
    await manager.update("example", enabled=True)
    await manager.close()
    assert plugin_type.stops == 1
    replacement = PluginManager(manager.session_factory, (plugin_type,))
    try:
        await replacement.start()
        assert (await replacement.inspect("example")).status == "running"
        assert plugin_type.starts == 2
    finally:
        await replacement.close()
    assert replacement.task is None
    async with manager.session_factory() as session:
        assert (await session.get(PluginSettings, "example")).enabled is True


async def test_other_process_reconciles_shared_desired_state(manager, plugin_type):
    other = PluginManager(manager.session_factory, (plugin_type,), interval=0.01)
    try:
        await other.start()
        await manager.update("example", enabled=True)
        async with asyncio.timeout(2):
            while other.runtime["example"].instance is None:
                await asyncio.sleep(0.01)
        await manager.update("example", enabled=False)
        async with asyncio.timeout(2):
            while other.runtime["example"].instance is not None:
                await asyncio.sleep(0.01)
    finally:
        await other.close()


async def test_unknown_plugin_and_duplicate_registration(manager, plugin_type):
    with pytest.raises(DomainError) as error:
        await manager.inspect("unknown")
    assert error.value.status_code == 404
    with pytest.raises(ValueError, match="Duplicate"):
        PluginManager(manager.session_factory, (plugin_type, plugin_type))


async def test_corrupt_settings_are_isolated_and_repairable(manager):
    async with manager.session_factory.begin() as session:
        session.add(PluginSettings(id="example", config=["invalid"]))
    await manager.start()
    state = (await manager.list_plugins())[0]
    assert state.status == "error"
    assert (
        await manager.update("example", config={"message": "repaired"})
    ).status == "disabled"
    assert (await manager.update("example", enabled=True)).status == "running"


async def test_failing_plugin_does_not_prevent_healthy_plugin_start(
    manager, plugin_type
):
    class Broken(plugin_type):
        manifest = plugin_type.manifest.model_copy(update={"id": "broken"})
        fail_start = True

    mixed = PluginManager(manager.session_factory, (Broken, plugin_type))
    async with manager.session_factory.begin() as session:
        session.add(PluginSettings(id="broken", enabled=True))
        session.add(PluginSettings(id="example", enabled=True))
    try:
        await mixed.start()
        assert (await mixed.inspect("broken")).status == "error"
        assert (await mixed.inspect("example")).status == "running"
    finally:
        await mixed.close()


async def test_start_timeout_runs_cleanup(manager, plugin_type):
    class Slow(plugin_type):
        async def start(self, context, config):  # noqa: ARG002
            await asyncio.sleep(10)

    timed = PluginManager(manager.session_factory, (Slow,), hook_timeout=0.01)
    try:
        state = await timed.update("example", enabled=True)
        assert state.status == "error"
        assert timed.runtime["example"].instance is None
        assert Slow.stops == 1
    finally:
        await timed.close()


async def test_settings_are_separate_from_plugin_data_and_timestamped(manager):
    await manager.update("example", config={"message": "first"})
    async with manager.session_factory() as session:
        initial = await session.get(PluginSettings, "example")
        created_at, updated_at = initial.created_at, initial.updated_at
    await manager.update("example", config={"message": "second"})
    async with manager.session_factory() as session:
        record = await session.get(PluginSettings, "example")
        assert record.config == {"message": "second"}
        assert record.created_at == created_at
        assert record.updated_at > updated_at
    assert "plugins.manager" not in await manager.store.list_namespaces()
    await manager.store.set_item(
        "plugins.manager", "example", {"enabled": True, "config": {}}
    )
    assert (await manager.inspect("example")).enabled is False


async def test_concurrent_config_and_activation_do_not_lose_updates(
    manager, plugin_type
):
    other = PluginManager(manager.session_factory, (plugin_type,))
    try:
        await asyncio.gather(
            manager.update("example", config={"message": "concurrent"}),
            other.update("example", enabled=True),
        )
        async with manager.session_factory() as session:
            record = await session.get(PluginSettings, "example")
            assert record.enabled is True
            assert record.config == {"message": "concurrent"}
    finally:
        await other.close()


async def test_navigation_setting_is_persisted_without_restart(manager, plugin_type):
    assert (await manager.inspect("example")).show_in_nav is False
    await manager.update("example", enabled=True)
    before = plugin_type.starts, plugin_type.stops
    state = await manager.update("example", show_in_nav=True)
    assert state.show_in_nav is True
    assert (plugin_type.starts, plugin_type.stops) == before
    other = PluginManager(manager.session_factory, (plugin_type,))
    try:
        assert (await other.inspect("example")).show_in_nav is True
    finally:
        await other.close()
    state = await manager.update("example", config={"message": "changed"})
    assert state.show_in_nav is True
    assert (await manager.update("example", enabled=False)).show_in_nav is True


async def test_manifest_metadata_validation_and_response(manager, plugin_type):
    from pydantic import ValidationError

    from app.modules.plugins.schemas import PluginManifest

    plugin_type.manifest = PluginManifest(
        id="example",
        name="Example",
        version="1.0",
        author="Team",
        homepage="https://example.com",
        license="MIT",
    )
    state = await manager.inspect("example")
    assert state.author == "Team"
    assert str(state.homepage) == "https://example.com/"
    assert state.license == "MIT"
    with pytest.raises(ValidationError):
        PluginManifest(
            id="unsafe", name="Unsafe", version="1", homepage="javascript:alert(1)"
        )


@pytest.mark.parametrize("fail_start", [False, True])
async def test_event_handlers_removed_on_stop_or_failed_start(
    manager, plugin_type, monkeypatch, fail_start
):
    from pydantic import BaseModel

    class Changed(BaseModel):
        pass

    seen = []

    async def start(_self, context, _config):
        context.events.register("example.changed", Changed)
        context.events.subscribe(
            "example.changed",
            lambda event, data, caller: seen.append((event, data, caller)),
        )
        if fail_start:
            raise RuntimeError("start failed")

    monkeypatch.setattr(plugin_type, "start", start)
    await manager.update("example", enabled=True)
    await manager.events.emit("example.changed", {})
    assert len(seen) == (0 if fail_start else 1)
    await manager.update("example", enabled=False)
    seen.clear()
    await manager.events.emit("example.changed", {})
    assert seen == []


async def test_job_rule_bindings_are_released_on_stop(manager, plugin_type):
    bindings = []

    def bind(event):
        bindings.append(event)
        return lambda: bindings.remove(event)

    original = plugin_type.start

    async def start(self, context, config):
        context.events.register("example.changed")
        context.bind_job_rules("example.changed")
        await original(self, context, config)

    plugin_type.start = start
    manager.job_rules = bind
    await manager.update("example", enabled=True)
    assert bindings == ["example.changed"]
    await manager.update("example", enabled=False)
    assert bindings == []

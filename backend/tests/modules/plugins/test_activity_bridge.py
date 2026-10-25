import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.domain_events import ApplicationCreated, register_events
from app.core.lifecycle import emit_lifecycle, register_lifecycle_events
from app.modules.plugins.examples.activity_bridge import ActivityBridge
from app.modules.plugins.service import PluginManager

pytestmark = pytest.mark.anyio


@pytest.fixture
async def activity_manager(db_engine):
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    manager = PluginManager(sessions, (ActivityBridge,))
    register_events(manager.events)
    register_lifecycle_events(manager.events)
    try:
        yield manager
    finally:
        await manager.close()


async def test_activity_mirror_and_derived_event(activity_manager):
    manager = activity_manager
    assert (await manager.inspect("activity_bridge")).status == "disabled"
    await manager.update("activity_bridge", enabled=True)
    received = []
    manager.events.subscribe(
        "activity.updated",
        lambda event, data, caller: received.append((event, data, caller)),
    )
    await manager.events.emit(
        "apps.created", ApplicationCreated(app_id="first"), caller="test.creator"
    )
    snapshot = await manager.store.get_item(
        "plugin.activity_bridge", "latest.apps.created"
    )
    assert snapshot["data"]["app_id"] == "first"
    assert snapshot["caller"] == "test.creator"
    assert snapshot["event"] == "apps.created"
    assert received == [
        (
            "activity.updated",
            {
                "namespace": "plugin.activity_bridge",
                "key": "latest.apps.created",
                "source_event": "apps.created",
            },
            "plugin.activity_bridge",
        )
    ]
    await manager.events.emit("apps.created", {"app_id": "second"})
    entries = await manager.store.get_namespace("plugin.activity_bridge")
    assert len(entries) == 1
    assert entries["latest.apps.created"]["data"]["app_id"] == "second"
    assert entries["latest.apps.created"]["caller"] is None
    await manager.update("activity_bridge", enabled=False)
    await manager.events.emit("apps.created", {"app_id": "ignored"})
    assert await manager.store.get_namespace("plugin.activity_bridge") == entries
    assert len(received) == 2


async def test_filters_and_restart_do_not_duplicate_handlers(activity_manager):
    manager = activity_manager
    await manager.update(
        "activity_bridge",
        enabled=True,
        config={"events": ["apps.created", "apps.created"]},
    )
    received = []
    manager.events.subscribe(
        "activity.updated", lambda event, data, caller: received.append(data)
    )
    await manager.events.emit("apps.created", {"app_id": "first"})
    assert len(received) == 1
    await manager.update("activity_bridge", config={"events": ["apps.created"]})
    await manager.events.emit("apps.created", {"app_id": "second"})
    assert len(received) == 2
    await manager.update("activity_bridge", config={"events": []})
    await manager.events.emit("apps.created", {"app_id": "ignored"})
    assert len(received) == 2


async def test_lifecycle_snapshots_before_plugin_cleanup(activity_manager):
    manager = activity_manager
    await manager.update("activity_bridge", enabled=True)
    source = object()
    for event in ("app.started", "app.stopping"):
        await emit_lifecycle(manager.events, event, "fastapi", source)
        snapshot = await manager.store.get_item(
            "plugin.activity_bridge", f"latest.{event}"
        )
        assert snapshot["event"] == event
        assert snapshot["caller"] == "fastapi"
        assert snapshot["data"]["application"] == "fastapi"
        assert snapshot["data"]["process"] == "api"
        assert "callerobject" not in snapshot
    before = await manager.store.get_namespace("plugin.activity_bridge")
    await manager.close()
    await emit_lifecycle(manager.events, "app.stopping", "fastapi", source)
    assert await manager.store.get_namespace("plugin.activity_bridge") == before

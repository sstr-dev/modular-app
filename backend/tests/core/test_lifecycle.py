from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from celery import Celery
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

import app.main as main
from app.workers.lifecycle import WorkerLifecycle


@pytest.mark.anyio
async def test_fastapi_lifecycle_before_resource_cleanup(db_engine, monkeypatch):
    app = FastAPI()
    seen = []
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    @asynccontextmanager
    async def database(_settings):
        yield sessions
        seen.append("database.closed")

    original = main.register_event_handlers

    def subscribe(bus):
        scope = original(bus)

        def fail(_event, _data, _caller):
            raise RuntimeError("cleanup failure")

        async def receive(event, data, caller, callerobject=None):
            assert callerobject is app
            assert caller == "fastapi"
            assert data.process == "api"
            assert app.state.module_session_factory is sessions
            seen.append(event)

        scope.subscribe("app.started", receive)
        scope.subscribe("app.stopping", fail)
        scope.subscribe("app.stopping", receive)
        return scope

    monkeypatch.setattr(main, "database_scope", database)
    monkeypatch.setattr(main, "register_event_handlers", subscribe)
    async with main.lifespan(app):
        assert seen == ["app.started"]
    assert seen == ["app.started", "app.stopping", "database.closed"]
    assert not hasattr(app.state, "event_bus")


def test_worker_lifecycle_identity_loop_and_duplicate_shutdown():
    import asyncio

    application = Celery("lifecycle-test", set_as_current=False)
    bridge = WorkerLifecycle(application)
    received = []
    loops = []

    async def receive(event, data, caller, callerobject=None):
        received.append((event, data.process, caller, callerobject))
        loops.append(asyncio.get_running_loop())

    bridge.bus.subscribe("app.started", receive)
    bridge.bus.subscribe("app.stopping", receive)
    sender = SimpleNamespace(app=application)
    bridge.ready(sender)
    bridge.ready(sender)
    bridge.stopping(sender)
    bridge.stopping(sender)
    assert received == [
        ("app.started", "worker", "celery", application),
        ("app.stopping", "worker", "celery", application),
    ]
    assert loops[0] is loops[1]
    assert loops[0].is_closed()


def test_worker_pool_and_foreign_application():
    application = Celery("lifecycle-pool-test", set_as_current=False)
    bridge = WorkerLifecycle(application)
    received = []
    bridge.bus.subscribe(
        "app.started", lambda event, data, caller: received.append(data.process)
    )
    bridge.ready(SimpleNamespace(app=object()))
    assert received == []
    bridge.dispatch("app.started", "pool", application)
    bridge.dispatch("app.stopping", "pool", application)
    assert received == ["pool"]
    assert bridge._runner is None


def test_solo_pool_cleanup_on_supervisor_shutdown():
    application = Celery("lifecycle-solo-test", set_as_current=False)
    bridge = WorkerLifecycle(application)
    received = []
    bridge.bus.subscribe(
        "app.stopping", lambda event, data, caller: received.append(data.process)
    )
    sender = SimpleNamespace(app=application)
    bridge.dispatch("app.started", "pool", application)
    bridge.ready(sender)
    bridge.stopping(sender)
    bridge.shutdown(sender)
    bridge.shutdown(sender)
    assert received == ["worker", "pool"]
    assert bridge._runner is None

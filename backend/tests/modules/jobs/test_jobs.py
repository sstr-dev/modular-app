from unittest.mock import AsyncMock

import httpx2
import pytest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.domain_events import ApplicationCreated, register_events
from app.core.event_bus import EventBus
from app.core.exceptions import DomainError
from app.modules.jobs import service, webhooks
from app.modules.jobs.events import RuleReceiver
from app.modules.jobs.models import Job
from app.modules.jobs.registry import Handler, JobContext, register
from app.modules.jobs.schemas import JobInput, RuleInput

pytestmark = pytest.mark.anyio


class Config(BaseModel):
    pass


@pytest.fixture
async def handler():
    execute = AsyncMock(return_value=None)
    unregister = register("test.handler", Handler(execute, Config))
    try:
        yield execute
    finally:
        unregister()


async def test_execution_and_duplicate_delivery(db, handler):
    job = await service.create_job(db, JobInput(handler="test.handler"), "actor")
    await service.execute(db, job.id)
    await service.execute(db, job.id)
    await db.refresh(job)
    assert job.status == "succeeded"
    assert job.attempts == 1
    assert job.finished_at is not None
    handler.assert_awaited_once()
    assert handler.call_args.args[1] == JobContext(job.id, 1, "actor")


async def test_concurrent_delivery_claims_once(db_engine, db, handler):
    import asyncio

    job = await service.create_job(db, JobInput(handler="test.handler"), None)
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def run():
        async with sessions() as session:
            await service.execute(session, job.id)

    await asyncio.gather(run(), run())
    handler.assert_awaited_once()


async def test_bounded_retry_and_safe_errors(db, handler):
    handler.side_effect = webhooks.RetryableJobError("private credentials")
    job = await service.create_job(
        db, JobInput(handler="test.handler", max_attempts=2), None
    )
    assert await service.execute(db, job.id) == 10
    await db.refresh(job)
    assert job.status == "retrying"
    job.retry_at = 0
    await db.commit()
    assert await service.execute(db, job.id) is None
    await db.refresh(job)
    assert job.status == "failed"
    assert job.attempts == 2
    assert "private" not in job.error
    await service.execute(db, job.id)
    assert handler.await_count == 2


async def test_permanent_failure_not_retried(db, handler):
    handler.side_effect = ValueError("secret")
    job = await service.create_job(db, JobInput(handler="test.handler"), None)
    await service.execute(db, job.id)
    await db.refresh(job)
    assert job.status == "failed"
    assert job.error == "Job handler failed"


@pytest.mark.usefixtures("handler")
async def test_broker_failure_keeps_job(db, monkeypatch):
    from app.workers.celery_app import celery_app

    def fail(*_args, **_kwargs):
        raise OSError("broker password")

    monkeypatch.setattr(celery_app, "send_task", fail)
    job = await service.create_job(db, JobInput(handler="test.handler"), None)
    await service.dispatch(db, job)
    await db.refresh(job)
    assert job.status == "queued"
    assert job.attempts == 0
    assert "broker password" not in job.error


@pytest.mark.usefixtures("handler")
async def test_rules_filter_snapshot_and_close(db_engine, db, monkeypatch):
    dispatch = AsyncMock()
    monkeypatch.setattr(service, "dispatch", dispatch)
    bus = EventBus()
    register_events(bus)
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    receiver = RuleReceiver(bus, sessions)
    receiver.bind("apps.created")
    receiver.bind("apps.created")
    await service.save_rule(
        db,
        RuleInput(
            name="apps",
            event="apps.created",
            handler="test.handler",
            conditions={"app_id": "target"},
        ),
        receiver.events,
    )
    await bus.emit("apps.created", ApplicationCreated(app_id="ignored"))
    await bus.emit(
        "apps.created",
        ApplicationCreated(app_id="target"),
        caller="test",
        callerobject=object(),
    )
    jobs = (await db.exec(select(Job))).all()
    assert len(jobs) == 1
    assert jobs[0].payload["data"]["data"]["app_id"] == "target"
    assert jobs[0].actor == "test"
    assert "callerobject" not in jobs[0].payload["data"]
    dispatch.assert_awaited_once()
    receiver.close()
    await bus.emit("apps.created", ApplicationCreated(app_id="target"))
    assert dispatch.await_count == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"config": {"url": "http://example.com"}},
        {"config": {"url": "https://user:secret@example.com"}},
        {"config": {"url": "https://example.com"}, "data": float("nan")},
        {"config": {"url": "https://example.com"}, "data": "x" * 65536},
    ],
)
async def test_invalid_payload_rejected(db, payload):
    with pytest.raises(DomainError):
        await service.create_job(db, JobInput(handler="webhook", payload=payload), None)
    assert not (await db.exec(select(Job))).all()


@pytest.mark.parametrize(
    "status,exception",
    [
        (204, None),
        (302, ValueError),
        (400, ValueError),
        (429, webhooks.RetryableJobError),
        (503, webhooks.RetryableJobError),
    ],
)
async def test_webhook_response_and_idempotency(monkeypatch, status, exception):
    real_client = httpx2.AsyncClient
    seen = []

    def respond(request):
        seen.append(request)
        return httpx2.Response(status, headers={"Location": "https://other.example"})

    def client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
        return real_client(transport=httpx2.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx2, "AsyncClient", client)
    payload = {"config": {"url": "https://example.com/hook"}, "data": {"event": "test"}}
    if exception:
        with pytest.raises(exception):
            await webhooks.deliver(payload, JobContext("job-id", 1, None))
    else:
        await webhooks.deliver(payload, JobContext("job-id", 1, None))
    assert len(seen) == 1
    assert seen[0].headers["Idempotency-Key"] == "job-id"


async def test_api_authorization_and_rule_crud(
    client, superuser_token_headers, normal_user_token_headers, monkeypatch
):
    monkeypatch.setattr(
        service, "dispatch", AsyncMock(side_effect=lambda session, job: job)
    )
    base = "/api/v1/jobs"
    assert (await client.get(base + "/")).status_code == 401
    assert (
        await client.get(base + "/", headers=normal_user_token_headers)
    ).status_code == 403
    headers = superuser_token_headers
    rule = {
        "name": "New apps",
        "event": "apps.created",
        "handler": "webhook",
        "config": {"url": "https://example.com/hook"},
    }
    response = await client.post(base + "/rules", json=rule, headers=headers)
    assert response.status_code == 201, response.text
    rule_id = response.json()["id"]
    response = await client.put(
        base + "/rules/" + rule_id, json={**rule, "enabled": False}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert len((await client.get(base + "/rules", headers=headers)).json()) == 1
    response = await client.post(
        base + "/",
        json={"handler": "webhook", "payload": {"config": rule["config"]}},
        headers=headers,
    )
    assert response.status_code == 201
    assert "payload" not in response.json()
    assert response.json()["actor"] is not None
    assert (
        await client.delete(base + "/rules/" + rule_id, headers=headers)
    ).status_code == 200
    response = await client.post(
        base + "/rules", json={**rule, "event": "unknown.event"}, headers=headers
    )
    assert response.status_code == 422


async def test_early_retry_keeps_schedule(db, handler):
    handler.side_effect = webhooks.RetryableJobError()
    job = await service.create_job(db, JobInput(handler="test.handler"), None)
    await service.execute(db, job.id)
    delay = await service.execute(db, job.id)
    assert 0 < delay <= 10
    assert handler.await_count == 1


async def test_task_adapter_uses_sql_outcome(db_engine, db, handler, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    from celery import Celery

    from app.modules.jobs import tasks

    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    @asynccontextmanager
    async def scope(_settings):
        yield sessions

    monkeypatch.setattr(tasks, "database_scope", scope)
    application = Celery("job-tests", broker="memory://")
    try:
        task = tasks.register_tasks(application)
        assert task.max_retries is None
        job = await service.create_job(db, JobInput(handler="test.handler"), None)
        result = await asyncio.to_thread(task.apply, args=[job.id])
        assert result.successful()
        handler.assert_awaited_once()
        handler.side_effect = ValueError("private error")
        failed_job = await service.create_job(
            db, JobInput(handler="test.handler"), None
        )
        result = await asyncio.to_thread(task.apply, args=[failed_job.id])
        assert result.failed()
        assert str(result.result) == "Job handler failed"
    finally:
        application.close()


async def test_rule_disable_and_unknown_handler(db, handler):
    with pytest.raises(DomainError):
        await service.create_job(db, JobInput(handler="unregistered"), None)
    rule = await service.save_rule(
        db,
        RuleInput(
            name="disabled", event="apps.created", enabled=False, handler="test.handler"
        ),
        ("apps.created",),
    )
    assert rule.enabled is False
    with pytest.raises(DomainError):
        await service.save_rule(
            db,
            RuleInput(name="unknown", event="unknown.event", handler="test.handler"),
            ("apps.created",),
        )
    assert handler.await_count == 0


class OtherConfig(BaseModel):
    required: str


@pytest.mark.usefixtures("handler")
async def test_invalid_rule_is_skipped_and_failures_are_contained(
    db_engine, db, monkeypatch, caplog
):
    dispatch = AsyncMock()
    monkeypatch.setattr(service, "dispatch", dispatch)
    bus = EventBus()
    register_events(bus)
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    receiver = RuleReceiver(bus, sessions)
    receiver.bind("apps.created")
    unregister = register("test.strict", Handler(AsyncMock(), OtherConfig))
    try:
        await service.save_rule(
            db,
            RuleInput(
                name="strict",
                event="apps.created",
                handler="test.strict",
                config={"required": "x"},
            ),
            receiver.events,
        )
    finally:
        # Handler disappears after saving: the rule becomes invalid.
        unregister()
    await service.save_rule(
        db,
        RuleInput(name="valid", event="apps.created", handler="test.handler"),
        receiver.events,
    )
    after = []
    bus.subscribe("apps.created", lambda *_args: after.append(True))
    await bus.emit("apps.created", ApplicationCreated(app_id="a"))
    jobs = (await db.exec(select(Job))).all()
    assert [job.handler for job in jobs] == ["test.handler"]
    assert "skipped: invalid job payload" in caplog.text
    assert after == [True]

    def broken():
        raise RuntimeError("database secret")

    receiver.sessions = broken
    receiver.invalidate()
    await bus.emit("apps.created", ApplicationCreated(app_id="b"))
    assert after == [True, True]
    assert "Event rules failed: apps.created" in caplog.text
    assert "database secret" not in caplog.text
    receiver.close()


@pytest.mark.usefixtures("handler")
async def test_rules_are_cached_until_invalidated(db_engine, db, monkeypatch):
    monkeypatch.setattr(service, "dispatch", AsyncMock())
    bus = EventBus()
    register_events(bus)
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    opened = []

    def sessions():
        opened.append(True)
        return factory()

    receiver = RuleReceiver(bus, sessions, ttl=3600)
    receiver.bind("apps.created")
    for _ in range(3):
        await bus.emit("apps.created", ApplicationCreated(app_id="a"))
    assert len(opened) == 1
    await service.save_rule(
        db,
        RuleInput(name="cached", event="apps.created", handler="test.handler"),
        receiver.events,
    )
    await bus.emit("apps.created", ApplicationCreated(app_id="a"))
    assert not (await db.exec(select(Job))).all()
    receiver.invalidate()
    await bus.emit("apps.created", ApplicationCreated(app_id="a"))
    assert len((await db.exec(select(Job))).all()) == 1
    receiver.close()


async def test_bindings_are_counted():
    bus = EventBus()
    register_events(bus)
    receiver = RuleReceiver(bus, None)
    first = receiver.bind("apps.created")
    second = receiver.bind("apps.created")
    first()
    first()
    assert receiver.events == ("apps.created",)
    second()
    assert receiver.events == ()

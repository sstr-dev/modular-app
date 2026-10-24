from contextlib import asynccontextmanager
from unittest.mock import Mock
from uuid import uuid4

import httpx2
import pytest
from celery import Celery
from celery.exceptions import Ignore, Retry
from redis.exceptions import RedisError

from app.core.exceptions import DomainError
from app.modules.apps import resilience, service, tasks
from app.modules.apps.models import ApplicationRecord
from app.modules.workers import store


def http_error(code, headers=None):
    response = httpx2.Response(
        code,
        headers=headers,
        request=httpx2.Request("GET", "https://api.github.com/private?token=secret"),
    )
    return httpx2.HTTPStatusError(
        "private credentials", request=response.request, response=response
    )


@pytest.mark.parametrize(
    "code,expected",
    [
        (400, False),
        (401, False),
        (403, False),
        (404, False),
        (408, True),
        (429, True),
        (500, True),
        (502, True),
        (503, True),
        (504, True),
    ],
)
def test_error_classification(code, expected):
    error = http_error(code)
    assert resilience.transient(error) is expected
    assert "private" not in resilience.reason(error)
    assert "secret" not in resilience.reason(error)


def test_rate_limit_wait_and_backoff():
    error = http_error(429, {"Retry-After": "120"})
    assert resilience.RetryableCheck(error, 0).delay >= 120
    assert 20 <= resilience.RetryableCheck(httpx2.ConnectError("secret"), 2).delay <= 23
    assert resilience.transient(http_error(403, {"x-ratelimit-remaining": "0"}))
    assert not resilience.transient(ValueError("unsafe ZIP"))


@pytest.mark.anyio
async def test_check_retry_keeps_slot_and_success_clears_error(db, monkeypatch):
    app = ApplicationRecord(
        id="retry-check",
        name="Check",
        install_method="github_release",
        repository="owner/app",
    )
    db.add(app)
    await db.commit()
    job = await service.create_job(db, app.id, "check")
    remote = Mock(side_effect=http_error(503))
    monkeypatch.setattr(service, "github_release", remote)
    with pytest.raises(resilience.RetryableCheck):
        await service.run_job(db, job.id, retry_attempt=0)
    await db.refresh(job)
    assert job.status == "queued"
    assert job.active_application_id == app.id
    with pytest.raises(DomainError):
        await service.create_job(db, app.id, "check")
    await db.rollback()
    remote.side_effect = None
    remote.return_value = {"tag_name": "v2"}
    # Refresh after rollback before accessing async ORM attributes.
    await db.refresh(job)
    await service.run_job(db, job.id, retry_attempt=1)
    await db.refresh(job)
    assert job.status == "succeeded"
    assert job.error is None
    assert job.active_application_id is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "operation,code,attempt",
    [("install", 503, 0), ("check", 404, 0), ("check", 503, 3)],
)
async def test_no_retry_for_unsafe_permanent_or_exhausted_jobs(
    db, monkeypatch, operation, code, attempt
):
    app = ApplicationRecord(
        id="no-retry",
        name="Check",
        install_method="github_release",
        repository="owner/app",
    )
    db.add(app)
    await db.commit()
    job = await service.create_job(db, app.id, operation)
    monkeypatch.setattr(service, "github_release", Mock(side_effect=http_error(code)))
    with pytest.raises(httpx2.HTTPStatusError):
        await service.run_job(db, job.id, retry_attempt=attempt)
    await db.refresh(job)
    assert job.status == "failed"
    assert job.active_application_id is None


@pytest.mark.parametrize("publish_error", [False, True])
def test_celery_retry_and_publication_failure(monkeypatch, publish_error):
    @asynccontextmanager
    async def session():
        yield object()

    @asynccontextmanager
    async def database(_):
        yield session

    async def run_job(*_, **__):
        raise resilience.RetryableCheck(http_error(503), 0)

    monkeypatch.setattr(tasks, "database_scope", database)
    monkeypatch.setattr(service, "run_job", run_job)
    changes = Mock()
    monkeypatch.setattr(store, "task_change", changes)
    celery = Celery("retry-test", broker="memory://")
    task = tasks.register_tasks(celery)
    retry = Mock(side_effect=RuntimeError("broker down") if publish_error else Retry())
    monkeypatch.setattr(task, "retry", retry)
    with pytest.raises(Ignore if publish_error else Retry):
        task.run("job-id")
    assert retry.call_args.kwargs["max_retries"] == 3
    assert changes.call_args_list[0].args[2] == "retrying"
    if publish_error:
        assert changes.call_args.kwargs["retry_at"] is None


@pytest.fixture
def redis_guard(monkeypatch):
    # Use isolated keys in the configured development Redis; never clear shared data.
    prefix = f"test-resilience:{uuid4().hex}"
    monkeypatch.setattr(store, "key", lambda suffix: f"{prefix}:{suffix}")
    try:
        with store.connection() as client:
            client.ping()
    except RedisError:
        pytest.skip("Redis/Valkey is not available")
    yield
    with store.connection() as client:
        keys = list(client.scan_iter(match=f"{prefix}:*"))
        if keys:
            client.delete(*keys)


@pytest.mark.usefixtures("redis_guard")
def test_shared_rate_limit(monkeypatch):
    monkeypatch.setattr(resilience.get_settings(), "GITHUB_REQUESTS_PER_MINUTE", 1)
    remote = Mock(return_value=httpx2.Response(200))
    with (
        httpx2.Client(transport=httpx2.MockTransport(remote)) as first,
        httpx2.Client(transport=httpx2.MockTransport(remote)) as second,
    ):
        with resilience.request(first, "https://api.github.com/a") as response:
            response.read()
        with pytest.raises(resilience.ServiceUnavailable):
            with resilience.request(second, "https://api.github.com/b"):
                pytest.fail("Rate limit must reject before the network call")
    assert remote.call_count == 1


@pytest.mark.usefixtures("redis_guard")
def test_circuit_opens_and_recovers(monkeypatch):
    monkeypatch.setattr(resilience.get_settings(), "GITHUB_FAILURE_THRESHOLD", 2)
    remote = Mock(return_value=httpx2.Response(503))
    with httpx2.Client(transport=httpx2.MockTransport(remote)) as client:
        for _ in range(2):
            with pytest.raises(httpx2.HTTPStatusError):
                with resilience.request(client, "https://api.github.com/a") as response:
                    response.raise_for_status()
        with pytest.raises(resilience.ServiceUnavailable):
            with resilience.request(client, "https://api.github.com/a"):
                pytest.fail("Open circuit must block the request")
        assert remote.call_count == 2
        with store.connection() as redis:
            redis.delete(
                store.key("external:github:api:open")
            )  # Simulate cooldown expiry.
        remote.return_value = httpx2.Response(200)
        with resilience.request(client, "https://api.github.com/a") as response:
            response.raise_for_status()


@pytest.mark.usefixtures("redis_guard")
def test_monitoring_retry_fields_and_terminal_states():
    store.task_change("task", "app.apps.run_job", "active", started_at=1, attempt=0)
    store.task_change(
        "task",
        "app.apps.run_job",
        "retrying",
        error="Service unavailable",
        retry_at=123,
    )
    assert store.read_task("task")["retry_at"] == 123
    store.task_change("task", "app.apps.run_job", "active", attempt=1)
    record = store.read_task("task")
    assert record["error"] is None and record["retry_at"] is None
    assert record["attempt"] == 1
    store.task_change("task", "app.apps.run_job", "succeeded")
    store.task_change("task", "app.apps.run_job", "retrying", attempt=2)
    assert store.read_task("task")["state"] == "succeeded"

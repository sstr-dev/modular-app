"""Worker lease semantics, unavailable registries and durable task attribution."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.config.settings import Settings
from app.core.database.session import Database
from app.core.workers.registry import (
    RegistryUnavailableError,
    WorkerPublisher,
    WorkerRegistry,
    lease_key,
    record_key,
)
from app.core.workers.schemas import WorkerIdentity, WorkerState, WorkerStatus
from app.modules.tasks.domain import ExamplePayload, TaskStatus
from app.modules.tasks.repository import TaskRepository
from app.modules.tasks.service import TaskService
from app.workers.main import build_worker
from app.workers.presence import WorkerController, WorkerPresence


def worker_status(state: WorkerState = WorkerState.BUSY) -> WorkerStatus:
    """Supply a valid registration with an active task for lease-expiry checks."""
    now = datetime.now(UTC)
    return WorkerStatus(
        id=uuid4(),
        name="test-worker@host",
        state=state,
        started_at=now,
        last_seen=now,
        concurrency=2,
        active_tasks=1,
        modules=("tasks",),
        task_types=("app.tasks.example",),
    )


@pytest.mark.parametrize("lease, expected", [("1", WorkerState.BUSY), (None, WorkerState.OFFLINE)])
async def test_lease_determines_presence_without_losing_identity(
    lease: str | None, expected: WorkerState
) -> None:
    status = worker_status()
    client = SimpleNamespace(
        zrevrangebyscore=AsyncMock(return_value=[str(status.id)]),
        mget=AsyncMock(return_value=[status.model_dump_json(), lease]),
        aclose=AsyncMock(),
    )
    with patch("app.core.workers.registry.AsyncRedis.from_url", return_value=client):
        registry = WorkerRegistry(Settings(_env_file=None))
    active = await registry.list()
    assert len(active.items) == (1 if lease else 0)
    page = await registry.list(active_only=False)
    assert page.items[0].id == status.id
    assert page.items[0].name == status.name
    assert page.items[0].state == expected
    assert page.items[0].active_tasks == (1 if lease else 0)
    await registry.close()
    client.aclose.assert_awaited_once()


async def test_expired_or_invalid_metadata_does_not_break_listing() -> None:
    client = SimpleNamespace(
        zrevrangebyscore=AsyncMock(return_value=[str(uuid4()), str(uuid4())]),
        mget=AsyncMock(return_value=[None, None, "invalid json", "1"]),
    )
    with patch("app.core.workers.registry.AsyncRedis.from_url", return_value=client):
        registry = WorkerRegistry(Settings(_env_file=None))
    assert (await registry.list()).items == []


async def test_registry_failure_is_unknown_not_an_empty_offline_list() -> None:
    client = SimpleNamespace(zrevrangebyscore=AsyncMock(side_effect=RedisConnectionError()))
    with patch("app.core.workers.registry.AsyncRedis.from_url", return_value=client):
        registry = WorkerRegistry(Settings(_env_file=None))
    with pytest.raises(RegistryUnavailableError):
        await registry.list()


def test_heartbeats_refresh_leases_and_shutdown_removes_them() -> None:
    settings = Settings(_env_file=None)
    status = worker_status()
    client = MagicMock()
    pipeline = client.pipeline.return_value.__enter__.return_value
    with patch("app.core.workers.registry.Redis.from_url", return_value=client):
        publisher = WorkerPublisher(settings)
    publisher.publish(status)
    pipeline.set.assert_any_call(
        lease_key(settings.worker_registry_prefix, status.id), "1", ex=settings.worker_ttl_seconds
    )
    pipeline.set.assert_any_call(
        record_key(settings.worker_registry_prefix, status.id),
        status.model_dump_json(),
        ex=settings.worker_retention_seconds,
    )
    pipeline.reset_mock()
    publisher.publish(status.model_copy(update={"state": WorkerState.OFFLINE, "active_tasks": 0}))
    pipeline.delete.assert_called_once_with(lease_key(settings.worker_registry_prefix, status.id))
    assert pipeline.set.call_count == 1
    pipeline.execute.assert_called_once()
    publisher.close()
    client.close.assert_called_once()


def test_heartbeat_recovers_from_outage_and_publishes_offline_at_shutdown() -> None:
    settings = Settings(_env_file=None)
    application = build_worker(settings)
    worker = cast(
        WorkerController,
        SimpleNamespace(
            app=application,
            hostname="test-worker@host",
            concurrency=2,
            state=SimpleNamespace(active_requests=[object()]),
        ),
    )
    step = WorkerPresence(worker)
    stop = MagicMock()
    stop.is_set.side_effect = [False, False, True]
    step._stop = stop
    publisher = MagicMock()
    publisher.publish.side_effect = [RedisConnectionError(), None, None]
    try:
        with patch("app.workers.presence.WorkerPublisher", return_value=publisher):
            step._run(worker)
        statuses = [call.args[0] for call in publisher.publish.call_args_list]
        assert [status.state for status in statuses] == [
            WorkerState.BUSY,
            WorkerState.BUSY,
            WorkerState.OFFLINE,
        ]
        assert all(str(status.id) == application.conf.worker_instance_id for status in statuses)
        assert statuses[0].active_tasks == 1
        assert statuses[-1].active_tasks == 0
        publisher.close.assert_called_once()
    finally:
        application.close()


async def test_only_claiming_worker_is_retained_and_retry_starts_unassigned(
    database: Database,
) -> None:
    queue = SimpleNamespace(dispatch=AsyncMock())
    service = TaskService(database, queue)
    task = await service.create(ExamplePayload())
    assert task.worker_id is None
    winner = WorkerIdentity(id=uuid4(), name="winner@host")
    other = WorkerIdentity(id=uuid4(), name="other@host")
    async with database.transaction() as session:
        assert await TaskRepository(session).claim(task.id, winner)
    async with database.transaction() as session:
        assert not await TaskRepository(session).claim(task.id, other)
    await service.cancel(task.id)
    original = await service.get(task.id)
    assert original is not None and original.status == TaskStatus.CANCELLED
    assert original.worker_id == winner.id and original.worker_name == winner.name
    retry = await service.retry(task.id)
    assert retry.worker_id is None and retry.worker_name is None
    page = await service.list()
    assert next(item for item in page.items if item.id == task.id).worker_id == winner.id


def test_each_worker_application_gets_a_unique_instance_id() -> None:
    first = build_worker(Settings(_env_file=None))
    second = build_worker(Settings(_env_file=None))
    try:
        assert first.conf.worker_instance_id != second.conf.worker_instance_id
    finally:
        first.close()
        second.close()


def test_worker_endpoint_reports_presence_and_registry_outage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.workers.schemas import WorkerPage

    status = worker_status()
    reader = AsyncMock(return_value=WorkerPage(items=[status], limit=100))
    monkeypatch.setattr(client.app.state.container.workers, "list", reader)
    response = client.get("/api/v1/workers")
    assert response.status_code == 200
    assert response.json()["items"][0]["id"] == str(status.id)
    assert client.get("/api/v1/workers?limit=1001").status_code == 422
    reader.side_effect = RegistryUnavailableError("internal connection detail")
    unavailable = client.get("/api/v1/workers")
    assert unavailable.status_code == 503
    assert unavailable.json() == {"detail": "Worker registry unavailable"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_heartbeat_seconds": 5, "worker_ttl_seconds": 10},
        {"worker_ttl_seconds": 90, "worker_retention_seconds": 60},
    ],
)
def test_presence_settings_require_safe_timeout_ordering(overrides: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, **overrides)


async def test_worker_archive_updates_one_snapshot_and_paginates(tmp_path) -> None:
    from datetime import timedelta

    from app.core.workers.history import WorkerArchive, WorkerRecord, read_history

    url = f"sqlite+aiosqlite:///{tmp_path / 'history.db'}"
    database = Database(url)
    try:
        async with database.engine.begin() as connection:
            await connection.run_sync(WorkerRecord.__table__.create)
        # Exercise persistence synchronously with the test, without a heartbeat thread.
        with patch("app.core.workers.history.threading.Thread"):
            archive = WorkerArchive(url)
        first = worker_status()
        second = worker_status()
        updated = first.model_copy(
            update={
                "last_seen": second.last_seen + timedelta(seconds=1),
                "state": WorkerState.OFFLINE,
                "active_tasks": 0,
            }
        )
        await archive._save(first)
        await archive._save(second)
        await archive._save(updated)
        page = await read_history(database, 1, 0)
        assert page.enabled and page.limit == 1 and page.offset == 0
        assert page.snapshots == [updated]
        assert (await read_history(database, 1, 1)).snapshots == [second]
        assert (await read_history(database, 1, 2)).snapshots == []
        archive.close()
    finally:
        await database.close()


def test_worker_archive_keeps_latest_snapshot_and_survives_storage_failure(caplog) -> None:
    from app.core.workers.history import WorkerArchive

    with patch("app.core.workers.history.threading.Thread") as thread:
        archive = WorkerArchive("unused")
    older, newest = worker_status(), worker_status()
    archive.submit(older)
    archive.submit(newest)
    archive.stopping.set()
    with patch.object(
        archive, "_save", new=AsyncMock(side_effect=OSError("private detail"))
    ) as save:
        archive._run()
    save.assert_awaited_once_with(newest)
    assert archive.pending.empty()
    assert "worker_metadata_persistence_unavailable" in caplog.text
    assert "private detail" not in caplog.text
    archive.close()
    thread.return_value.join.assert_called_once_with(timeout=3)

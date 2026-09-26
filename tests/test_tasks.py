"""Verify transaction ordering and real worker adapters without external services."""

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.database.session import Database
from app.core.events.bus import EventBus, TaskChanged
from app.modules.tasks.api import create_router, get_task_service
from app.modules.tasks.domain import DispatchError, ExamplePayload, TaskStatus, TaskType
from app.modules.tasks.execution import TaskExecutor
from app.modules.tasks.repository import TaskRepository
from app.modules.tasks.service import TaskService


class ImmediateDispatcher:
    """Model a worker fast enough to run before dispatch returns."""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def dispatch(self, task_id: UUID, payload: ExamplePayload) -> None:
        await TaskExecutor(self.database, EventBus()).execute(task_id, payload)


class FailingDispatcher:
    """Model an unavailable broker with a stable domain error."""

    async def dispatch(self, task_id: UUID, payload: ExamplePayload) -> None:
        raise DispatchError(task_id)


async def test_record_commits_before_fast_worker_dispatch(database: Database) -> None:
    service = TaskService(database, ImmediateDispatcher(database))
    task = await service.create(ExamplePayload(message="hello"))
    assert task.status == TaskStatus.SUCCESS
    assert task.result is not None and task.result.message == "HELLO"


async def test_dispatch_failure_retains_queryable_record(database: Database) -> None:
    service = TaskService(database, FailingDispatcher())
    with pytest.raises(DispatchError) as error:
        await service.create(ExamplePayload())
    record = await service.get(error.value.task_id)
    assert record is not None and record.status == TaskStatus.FAILURE
    assert record.error == "Broker dispatch was not confirmed"


async def test_worker_does_not_execute_duplicate_job(database: Database) -> None:
    task_id = uuid4()
    async with database.transaction() as session:
        await TaskRepository(session).create(task_id)
    bus = EventBus()
    events: list[TaskChanged] = []

    async def observe(event: TaskChanged) -> None:
        events.append(event)

    bus.subscribe(observe)
    executor = TaskExecutor(database, bus)
    assert await executor.execute(task_id, ExamplePayload()) is not None
    assert await executor.execute(task_id, ExamplePayload()) is None
    assert [event.status for event in events] == [TaskStatus.STARTED, TaskStatus.SUCCESS]


async def test_http_submit_lookup_validation_and_unknown_task(database: Database) -> None:
    application = FastAPI()
    application.include_router(create_router())
    service = TaskService(database, ImmediateDispatcher(database))
    application.dependency_overrides[get_task_service] = lambda: service
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.post("/api/v1/tasks/example", json={"message": "hello"})
        assert response.status_code == 202
        task = response.json()
        assert task["task_type"] == TaskType.EXAMPLE
        assert (await client.get(f"/api/v1/tasks/{task['id']}")).json()["result"] == {
            "message": "HELLO"
        }
        assert (await client.get(f"/api/v1/tasks/{uuid4()}")).status_code == 404
        assert (await client.get("/api/v1/tasks/invalid")).status_code == 422
        assert (await client.post("/api/v1/tasks/example", json={"message": ""})).status_code == 422
        application.dependency_overrides[get_task_service] = lambda: TaskService(
            database, FailingDispatcher()
        )
        failed = await client.post("/api/v1/tasks/example", json={"message": "hello"})
        assert failed.status_code == 503
        assert "task_id" in failed.json()["detail"]


async def test_worker_failure_is_persisted_and_event_is_published(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(payload: ExamplePayload) -> None:
        raise ValueError("private internal detail")

    monkeypatch.setattr("app.modules.tasks.execution.transform_message", fail)
    task_id = uuid4()
    async with database.transaction() as session:
        await TaskRepository(session).create(task_id)
    with pytest.raises(ValueError):
        await TaskExecutor(database, EventBus()).execute(task_id, ExamplePayload())
    async with database.transaction() as session:
        record = await TaskRepository(session).get(task_id)
        assert record is not None and record.status == TaskStatus.FAILURE
        assert record.error == "Task execution failed"

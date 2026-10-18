"""Verify transaction ordering and real worker adapters without external services."""

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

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


@pytest.mark.parametrize("report", [True, False])
async def test_progress_execution_commits_result_and_optional_percentages(
    database: Database, report: bool
) -> None:
    from app.modules.tasks.domain import ProgressPayload

    payload = ProgressPayload(steps=2, delay_seconds=0.1, report_progress=report)
    task_id = uuid4()
    async with database.transaction() as session:
        await TaskRepository(session).create(task_id, payload)
    events: list[TaskChanged] = []
    bus = EventBus()

    async def observe(event: TaskChanged) -> None:
        events.append(event)

    bus.subscribe(observe)
    result = await TaskExecutor(database, bus).execute(task_id, payload)
    assert result is not None and result.model_dump() == {"completed_steps": 2, "sum_squares": 5}
    assert [event.progress for event in events] == ([None, 50, 99, 100] if report else [None, None])
    async with database.transaction() as session:
        record = await TaskRepository(session).get(task_id)
        assert record is not None and record.status == TaskStatus.SUCCESS
        assert record.result == result.model_dump()
        assert record.progress == (100 if report else None)


@pytest.mark.parametrize("completed,total", [(-1, 2), (3, 2), (0, 0)])
async def test_invalid_progress_is_rejected(database: Database, completed: int, total: int) -> None:
    with pytest.raises(ValueError, match="Invalid completed/total"):
        await TaskExecutor(database, EventBus()).report_progress(uuid4(), completed, total)


async def test_progress_cancellation_preserves_partial_state(database: Database) -> None:
    from app.modules.tasks.domain import ProgressPayload

    task_id = uuid4()
    payload = ProgressPayload(steps=2, delay_seconds=0.1)
    async with database.transaction() as session:
        await TaskRepository(session).create(task_id, payload)
    events: list[TaskChanged] = []
    bus = EventBus()

    async def cancel_after_progress(event: TaskChanged) -> None:
        events.append(event)
        if event.progress == 50:
            async with database.transaction() as session:
                assert await TaskRepository(session).cancel(task_id)

    bus.subscribe(cancel_after_progress)
    executor = TaskExecutor(database, bus)
    assert await executor.execute(task_id, payload) is None
    assert not await executor.report_progress(task_id, 2, 2)
    assert [event.progress for event in events] == [None, 50]
    async with database.transaction() as session:
        record = await TaskRepository(session).get(task_id)
        assert record is not None and record.status == TaskStatus.CANCELLED
        assert record.progress == 50 and record.result is None


async def test_cancellation_wins_over_successful_computation(database: Database) -> None:
    task_id = uuid4()
    async with database.transaction() as session:
        await TaskRepository(session).create(task_id)
    bus = EventBus()
    events: list[TaskChanged] = []

    async def cancel_on_start(event: TaskChanged) -> None:
        events.append(event)
        if event.status == TaskStatus.STARTED:
            async with database.transaction() as session:
                assert await TaskRepository(session).cancel(task_id)

    bus.subscribe(cancel_on_start)
    assert await TaskExecutor(database, bus).execute(task_id, ExamplePayload()) is None
    assert [event.status for event in events] == [TaskStatus.STARTED]
    async with database.transaction() as session:
        record = await TaskRepository(session).get(task_id)
        assert record is not None and record.status == TaskStatus.CANCELLED
        assert record.result is None

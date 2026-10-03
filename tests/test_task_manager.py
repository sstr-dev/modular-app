"""Task manager contracts, retained-input retries and cooperative cancellation."""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from app.core.database.session import Database
from app.core.events.bus import EventBus, TaskChanged
from app.modules.tasks.api import create_router, get_task_service
from app.modules.tasks.domain import ExamplePayload, TaskStatus
from app.modules.tasks.execution import TaskExecutor
from app.modules.tasks.repository import TaskRepository
from app.modules.tasks.service import TaskService


class Queue:
    """Retain dispatch inputs without running a worker or contacting a broker."""

    def __init__(self) -> None:
        self.jobs: list[tuple[UUID, ExamplePayload]] = []

    async def dispatch(self, task_id: UUID, payload: ExamplePayload) -> None:
        self.jobs.append((task_id, payload))


@pytest.fixture
async def manager(database: Database) -> AsyncIterator[AsyncClient]:
    application = FastAPI()
    application.include_router(create_router())
    service = TaskService(database, Queue())
    application.dependency_overrides[get_task_service] = lambda: service
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client


async def test_task_list_pagination_filter_and_input_validation(manager: AsyncClient) -> None:
    identifiers = []
    for message in ("first", "second", "third"):
        response = await manager.post("/api/v1/tasks/example", json={"message": message})
        assert response.status_code == 202
        identifiers.append(response.json()["id"])
    page = (await manager.get("/api/v1/tasks?limit=2")).json()
    assert page["total"] == 3
    assert [task["id"] for task in page["items"]] == identifiers[::-1][:2]
    second = (await manager.get("/api/v1/tasks?limit=2&offset=2")).json()
    assert [task["id"] for task in second["items"]] == identifiers[:1]
    assert second["items"][0]["can_cancel"]
    assert not second["items"][0]["can_retry"]
    await manager.post(f"/api/v1/tasks/{identifiers[0]}/cancel")
    filtered = (await manager.get("/api/v1/tasks?status=CANCELLED")).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == identifiers[0]
    for query in ("limit=0", "limit=101", "offset=-1", "status=invalid"):
        assert (await manager.get(f"/api/v1/tasks?{query}")).status_code == 422
    assert (
        await manager.post("/api/v1/tasks/example", json={"duration_seconds": 61})
    ).status_code == 422


async def test_cancel_is_idempotent_and_retry_creates_new_attempt(manager: AsyncClient) -> None:
    payload = {"message": "retained message", "duration_seconds": 7}
    original = (await manager.post("/api/v1/tasks/example", json=payload)).json()
    task_id = original["id"]
    for _ in range(2):
        cancelled = await manager.post(f"/api/v1/tasks/{task_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"
        assert cancelled.json()["can_retry"]
    response = await manager.post(f"/api/v1/tasks/{task_id}/retry")
    assert response.status_code == 202
    retried = response.json()
    assert retried["id"] != task_id
    assert retried["payload"] == payload
    assert retried["status"] == "PENDING"
    assert (await manager.get(f"/api/v1/tasks/{task_id}")).json()["status"] == "CANCELLED"
    assert (await manager.post(f"/api/v1/tasks/{retried['id']}/retry")).status_code == 409


async def test_terminal_and_legacy_tasks_reject_invalid_controls(
    manager: AsyncClient, database: Database
) -> None:
    task_id = uuid4()
    async with database.transaction() as session:
        repository = TaskRepository(session)
        await repository.create(task_id)
        await repository.update_status(task_id, TaskStatus.FAILURE)
    assert (await manager.post(f"/api/v1/tasks/{task_id}/retry")).status_code == 409
    assert (await manager.post(f"/api/v1/tasks/{task_id}/cancel")).status_code == 409
    for action in ("cancel", "retry"):
        assert (await manager.post(f"/api/v1/tasks/{uuid4()}/{action}")).status_code == 404


async def test_cancelled_queued_task_is_not_executed(database: Database) -> None:
    service = TaskService(database, Queue())
    record = await service.create(ExamplePayload(message="never run"))
    await service.cancel(record.id)
    result = await TaskExecutor(database, EventBus()).execute(record.id, ExamplePayload())
    assert result is None
    cancelled = await service.get(record.id)
    assert cancelled is not None and cancelled.status == TaskStatus.CANCELLED
    assert cancelled.result is None


async def test_cancellation_wins_against_worker_success(database: Database) -> None:
    service = TaskService(database, Queue())
    record = await service.create(ExamplePayload())
    events = EventBus()
    observed = []

    async def cancel_started(event: TaskChanged) -> None:
        observed.append(event.status)
        if event.status == TaskStatus.STARTED:
            await service.cancel(event.task_id)

    events.subscribe(cancel_started)
    result = await TaskExecutor(database, events).execute(record.id, ExamplePayload())
    assert result is None
    cancelled = await service.get(record.id)
    assert cancelled is not None and cancelled.status == TaskStatus.CANCELLED
    assert observed == [TaskStatus.STARTED]


async def test_running_example_observes_cancel_between_steps(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = TaskService(database, Queue())
    record = await service.create(ExamplePayload(duration_seconds=5))
    waits = []

    async def cancel_during_wait(seconds: int) -> None:
        waits.append(seconds)
        await service.cancel(record.id)

    monkeypatch.setattr("app.modules.tasks.execution.asyncio.sleep", cancel_during_wait)
    result = await TaskExecutor(database, EventBus()).execute(
        record.id, ExamplePayload(duration_seconds=5)
    )
    assert result is None
    assert waits == [1]

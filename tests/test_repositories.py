"""Cover persisted state, unknown identifiers, and duplicate execution protection."""

from uuid import uuid4

from app.core.database.session import Database
from app.modules.tasks.domain import ExampleResult, TaskStatus
from app.modules.tasks.repository import TaskRepository


async def test_unknown_task_returns_none(database: Database) -> None:
    async with database.transaction() as session:
        assert await TaskRepository(session).get(uuid4()) is None


async def test_task_lifecycle_persists_across_sessions(database: Database) -> None:
    task_id = uuid4()
    async with database.transaction() as session:
        record = await TaskRepository(session).create(task_id)
        assert record.celery_task_id == str(task_id)
    async with database.transaction() as session:
        repository = TaskRepository(session)
        assert await repository.claim(task_id)
        assert not await repository.claim(task_id)
        await repository.update_status(
            task_id, TaskStatus.SUCCESS, result=ExampleResult(message="DONE")
        )
    async with database.transaction() as session:
        record = await TaskRepository(session).get(task_id)
        assert record is not None
        assert record.status == TaskStatus.SUCCESS
        assert record.result == {"message": "DONE"}

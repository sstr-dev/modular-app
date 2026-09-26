"""Check session rollback, connection pragmas and isolation."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.database.session import Database
from app.modules.tasks.repository import TaskRepository


async def test_exception_rolls_back_transaction(database: Database) -> None:
    task_id = uuid4()
    with pytest.raises(ValueError, match="abort"):
        async with database.transaction() as session:
            await TaskRepository(session).create(task_id)
            raise ValueError("abort")
    async with database.transaction() as session:
        assert await TaskRepository(session).get(task_id) is None


async def test_sessions_are_independent_and_foreign_keys_enabled(database: Database) -> None:
    async with database.transaction() as first, database.transaction() as second:
        assert first is not second
        assert await first.scalar(text("PRAGMA foreign_keys")) == 1


async def test_cancellation_rolls_back_transaction(database: Database) -> None:
    import asyncio

    task_id = uuid4()
    with pytest.raises(asyncio.CancelledError):
        async with database.transaction() as session:
            await TaskRepository(session).create(task_id)
            raise asyncio.CancelledError
    async with database.transaction() as session:
        assert await TaskRepository(session).get(task_id) is None

"""Isolated databases and transport fakes, never the developer's data file."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.database.session import Database
from app.modules.registry import registered_metadata
from app.modules.tasks.domain import ExamplePayload


class RecordingDispatcher:
    """Record jobs without connecting to a real broker."""

    def __init__(self) -> None:
        self.jobs: list[tuple[UUID, ExamplePayload]] = []

    async def dispatch(self, task_id: UUID, payload: ExamplePayload) -> None:
        self.jobs.append((task_id, payload))


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    async with database.engine.begin() as connection:
        await connection.run_sync(registered_metadata().create_all)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
        events_enabled=False,
    )
    with TestClient(create_app(settings, RecordingDispatcher())) as client:
        yield client

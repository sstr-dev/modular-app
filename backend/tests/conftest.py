import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

# Tests use a disposable database, never the application's configured database.
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["FASTAPI_ENV"] = "development"
os.environ["DEBUG"] = "false"

from app.api.deps import get_db  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.db import create_db_engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from tests.utils.user import authentication_token_from_email  # noqa: E402
from tests.utils.utils import get_superuser_token_headers  # noqa: E402


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        settings, "FIRST_SUPERUSER_PASSWORD", SecretStr("test-password-123")
    )
    monkeypatch.setattr(settings, "FIRST_SUPERUSER_PASSWORD_FILE", None)
    monkeypatch.setattr("app.api.routes.login.send_email", lambda **kwargs: None)
    monkeypatch.setattr("app.api.routes.users.send_email", lambda **kwargs: None)


@pytest.fixture
async def db_engine(tmp_path: Path, anyio_backend: str) -> AsyncGenerator[AsyncEngine]:  # noqa: ARG001
    # TEST_DATABASE_URL must point to a dedicated, disposable test database.
    url = os.environ.get(
        "TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    )
    engine = create_db_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(SQLModel.metadata.create_all)
        yield engine
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(SQLModel.metadata.drop_all)
        await engine.dispose()


@pytest.fixture
async def db(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession]:
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        await init_db(session)
        yield session


@pytest.fixture
async def client(
    db_engine: AsyncEngine,
    db: AsyncSession,  # noqa: ARG001
) -> AsyncGenerator[AsyncClient]:
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db() -> AsyncGenerator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
async def superuser_token_headers(client: AsyncClient) -> dict[str, str]:
    return await get_superuser_token_headers(client)


@pytest.fixture
async def normal_user_token_headers(
    client: AsyncClient, db: AsyncSession
) -> dict[str, str]:
    return await authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )

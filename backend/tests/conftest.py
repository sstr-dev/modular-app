import asyncio
import os
import shutil
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from httpx2 import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

# Never use application credentials, frontend assets or its database in fixtures.
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["FASTAPI_ENV"] = "development"
os.environ["DEBUG"] = "false"
os.environ["SERVE_FRONTEND"] = "false"
os.environ["PROJECT_NAME"] = "Backend tests"
os.environ["SECRET_KEY"] = "test-only-secret-key-not-for-deployment"

from app.core.config import (  # noqa: E402
    DatabaseSettings,
    EncryptionSettings,
    get_app_settings,
    get_database_settings,
)
from app.modules.auth.config import get_settings as get_auth_settings  # noqa: E402

# Settings may have been loaded by another test module before this conftest.
get_app_settings.cache_clear()
get_database_settings.cache_clear()
get_auth_settings.cache_clear()

from app.core.database import configure_sqlite  # noqa: E402
from app.core.dependencies import get_session  # noqa: E402
from app.core.models import mapper_registry  # noqa: E402
from app.core.storage import base as storage_base  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.notifications import config as notification_config  # noqa: E402
from app.modules.notifications import service as notification_service  # noqa: E402
from app.modules.registry import load_models  # noqa: E402
from app.modules.users import service as user_service  # noqa: E402
from app.modules.users.bootstrap import initialize_user  # noqa: E402
from app.modules.users.config import BootstrapSettings  # noqa: E402
from app.modules.users.schemas import UserCreate, UserUpdate  # noqa: E402
from tests.utils.utils import (  # noqa: E402
    TEST_PASSWORD,
    TEST_SUPERUSER_EMAIL,
    TEST_USER_EMAIL,
)


@pytest.fixture
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import encryption
    from app.modules.app_settings import sections

    settings = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=Fernet.generate_key().decode("ascii")
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    monkeypatch.setattr(sections, "get_encryption_settings", lambda: settings)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def module_settings_cache():
    from app.modules.app_settings import sections

    sections.bind(None)
    yield
    sections.bind(None)


@pytest.fixture(autouse=True)
def test_settings(monkeypatch: pytest.MonkeyPatch) -> BootstrapSettings:
    monkeypatch.setattr(notification_service, "send_email", lambda **kwargs: None)
    mail_settings = notification_config.get_settings()
    monkeypatch.setattr(mail_settings, "SMTP_HOST", None)
    monkeypatch.setattr(mail_settings, "SMTP_USER", None)
    monkeypatch.setattr(mail_settings, "SMTP_PASSWORD", None)
    monkeypatch.setattr(mail_settings, "EMAILS_FROM_EMAIL", "no-reply@example.com")
    # A developer's PLUGINS_DEV_DIR must not load plugins into every test app.
    from app.modules.plugins.config import get_settings as plugin_settings

    monkeypatch.setattr(plugin_settings(), "PLUGINS_DEV_DIR", None)
    return BootstrapSettings(
        _env_file=None,
        FIRST_SUPERUSER=TEST_SUPERUSER_EMAIL,
        FIRST_SUPERUSER_PASSWORD=SecretStr(TEST_PASSWORD),
        FIRST_SUPERUSER_PASSWORD_FILE=None,
        FIRST_SUPERUSER_DISPLAY_NAME="Test administrator",
    )


@pytest.fixture(scope="session")
def sqlite_template(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    """Build the empty schema once; each test still gets its own database."""
    if os.environ.get("TEST_DATABASE_URL"):
        return None
    path = tmp_path_factory.mktemp("schema") / "template.db"
    load_models()
    engine = create_engine(f"sqlite:///{path}")
    try:
        mapper_registry.metadata.create_all(engine)
    finally:
        engine.dispose()
    return path


@pytest.fixture
async def db_engine(
    tmp_path: Path,
    sqlite_template: Path | None,
    anyio_backend: str,  # noqa: ARG001
) -> AsyncGenerator[AsyncEngine]:
    # TEST_DATABASE_URL must point to a dedicated, disposable test database.
    config = DatabaseSettings(
        _env_file=None,
        DATABASE_URL=os.environ.get(
            "TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
        ),
        SQLALCHEMY_ECHO=False,
    )
    external_database = sqlite_template is None
    if sqlite_template is not None:
        await asyncio.to_thread(shutil.copyfile, sqlite_template, tmp_path / "test.db")
    load_models()
    engine = create_async_engine(config.DATABASE_URL, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        event.listen(engine.sync_engine, "connect", configure_sqlite)
    try:
        if external_database:
            async with engine.begin() as connection:
                await connection.run_sync(mapper_registry.metadata.create_all)
        yield engine
    finally:
        try:
            if external_database:
                async with engine.begin() as connection:
                    await connection.run_sync(mapper_registry.metadata.drop_all)
        finally:
            await engine.dispose()


@pytest.fixture
async def db(
    db_engine: AsyncEngine, test_settings: BootstrapSettings
) -> AsyncGenerator[AsyncSession]:
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        await initialize_user(session, test_settings)
        yield session


@pytest.fixture
async def client(
    db_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    db: AsyncSession,  # noqa: ARG001
) -> AsyncGenerator[AsyncClient]:
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_session() -> AsyncGenerator[AsyncSession]:
        async with sessions() as session:
            yield session

    @asynccontextmanager
    async def test_database_scope(_settings):
        yield sessions

    # Built-in plugins access the database during lifespan startup already.
    monkeypatch.setattr("app.main.database_scope", test_database_scope)

    previous_override = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = override_get_session
    try:
        async with app.router.lifespan_context(app):
            # Keep lifespan consumers on the same disposable database as requests.
            app.state.module_session_factory = sessions
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as http_client:
                yield http_client
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous_override


async def _token_headers(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token",
        data={"username": email, "password": TEST_PASSWORD},
    )
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
async def superuser_token_headers(
    client: AsyncClient, test_settings: BootstrapSettings
) -> dict[str, str]:
    return await _token_headers(client, test_settings.FIRST_SUPERUSER)


@pytest.fixture
async def normal_user_token_headers(
    client: AsyncClient, db: AsyncSession
) -> dict[str, str]:
    email = TEST_USER_EMAIL
    user = await user_service.get_user_by_email(session=db, email=email)
    if user is None:
        await user_service.create_user(
            session=db, user_create=UserCreate(email=email, password=TEST_PASSWORD)
        )
    else:
        await user_service.update_user(
            session=db, db_user=user, user_in=UserUpdate(password=TEST_PASSWORD)
        )
    return await _token_headers(client, email)


@pytest.fixture
async def redis_available() -> AsyncGenerator[None]:
    """Skip tests that need Redis/Valkey (agent comms, live dashboard) without it."""
    from redis.asyncio import Redis
    from redis.exceptions import RedisError

    from app.modules.agents.config import get_settings as get_agent_settings

    client = Redis.from_url(
        get_agent_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
    )
    try:
        await client.ping()
    except RedisError, OSError:
        pytest.skip(
            "Redis/Valkey not reachable; start it with scripts/containers.sh start"
        )
    finally:
        await client.aclose()
    yield


@pytest.fixture(autouse=True)
def blob_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated local blob store per test; never the real data directory."""
    root = tmp_path / "storage"
    monkeypatch.setattr(storage_base.get_storage_settings(), "STORAGE_DIR", root)
    monkeypatch.setattr(
        storage_base.get_storage_settings(), "STORAGE_STAGING_DIR", None
    )
    storage_base.get_store.cache_clear()
    yield root
    storage_base.get_store.cache_clear()

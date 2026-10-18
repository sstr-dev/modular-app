import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.db import create_db_engine


def make_settings(url: str) -> Settings:
    return Settings(
        _env_file=None,
        PROJECT_NAME="Test",
        SECRET_KEY="test-secret-with-enough-characters",
        DATABASE_URL=url,
        FIRST_SUPERUSER="admin@example.com",
    )


@pytest.mark.parametrize(
    ("url", "driver"),
    [
        ("postgres://user:secret@localhost/test", "postgresql+psycopg"),
        ("postgresql://user:secret@localhost/test", "postgresql+psycopg"),
        ("postgresql+psycopg://user:secret@localhost/test", "postgresql+psycopg"),
        ("sqlite:///./data/test.db", "sqlite+aiosqlite"),
        ("sqlite+pysqlite:///:memory:", "sqlite+aiosqlite"),
        ("sqlite+aiosqlite:///:memory:", "sqlite+aiosqlite"),
    ],
)
def test_database_url_selects_async_driver(url: str, driver: str) -> None:
    normalized = make_settings(url).DATABASE_URL
    assert make_url(normalized).drivername == driver
    # No connection is opened; both installed dialects must support AsyncEngine.
    engine = create_db_engine(normalized)
    assert engine.dialect.is_async


@pytest.mark.parametrize(
    "url", ["mysql://localhost/test", "invalid", "sqlite://host/test"]
)
def test_invalid_database_url(url: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(url)


def test_database_password_is_preserved() -> None:
    settings = make_settings("postgresql://user:p%40ss%25word@localhost/test")
    assert make_url(settings.DATABASE_URL).password == "p@ss%word"

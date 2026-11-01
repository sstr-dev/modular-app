import base64

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import DatabaseSettings, EncryptionSettings
from app.core.database import database_scope


def make_settings(url: str) -> DatabaseSettings:
    return DatabaseSettings(
        _env_file=None,
        DATABASE_URL=url,
        SQLALCHEMY_ECHO=False,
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
@pytest.mark.anyio
async def test_database_url_selects_async_driver(url: str, driver: str) -> None:
    normalized = make_settings(url).DATABASE_URL
    assert make_url(normalized).drivername == driver
    # No connection is opened; both installed dialects must support AsyncEngine.
    async with database_scope(make_settings(url)) as sessions:
        engine = sessions.kw["bind"]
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


@pytest.mark.parametrize("field", ["DB_ENC_KEY", "OIDC_ENC_KEY"])
@pytest.mark.parametrize("size", [31, 32, 33])
def test_encryption_key_length(field: str, size: int) -> None:
    key = base64.urlsafe_b64encode(b"\xff" * size).decode("ascii")
    values = {"DB_ENC_KEY": None, "OIDC_ENC_KEY": None, field: key}
    if size == 32:
        settings = EncryptionSettings(_env_file=None, **values)
        assert getattr(settings, field).get_secret_value() == key
    else:
        with pytest.raises(ValidationError):
            EncryptionSettings(_env_file=None, **values)


@pytest.mark.parametrize("field", ["DB_ENC_KEY", "OIDC_ENC_KEY"])
@pytest.mark.parametrize(
    "key",
    [
        "",
        "invalid-secret",
        "ü" * 44,
        "/" * 43 + "=",
        "A" * 43,
        "g" * 64,
        "a" * 62,
        "a" * 66,
        "a " * 32,
    ],
)
def test_invalid_encryption_key(field: str, key: str) -> None:
    with pytest.raises(ValidationError) as error:
        EncryptionSettings(
            _env_file=None, **{"DB_ENC_KEY": None, "OIDC_ENC_KEY": None, field: key}
        )
    assert "URL-safe Base64 encoding of 32 bytes" in str(error.value)
    if key:
        assert key not in str(error.value)


def test_encryption_keys_are_optional() -> None:
    settings = EncryptionSettings(_env_file=None, DB_ENC_KEY=None, OIDC_ENC_KEY=None)
    assert settings.DB_ENC_KEY is None and settings.OIDC_ENC_KEY is None


@pytest.mark.parametrize("field", ["DB_ENC_KEY", "OIDC_ENC_KEY"])
@pytest.mark.parametrize("uppercase", [False, True])
def test_hex_encryption_key_is_normalized(field: str, uppercase: bool) -> None:
    from cryptography.fernet import Fernet

    raw = bytes(range(32))
    key = raw.hex().upper() if uppercase else raw.hex()
    settings = EncryptionSettings(
        _env_file=None, **{"DB_ENC_KEY": None, "OIDC_ENC_KEY": None, field: key}
    )
    normalized = getattr(settings, field).get_secret_value()
    expected = base64.urlsafe_b64encode(raw)
    assert normalized == expected.decode("ascii")
    token = Fernet(expected).encrypt(b"secret")
    assert Fernet(normalized).decrypt(token) == b"secret"

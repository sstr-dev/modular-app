import pytest
from cryptography.fernet import Fernet

from app.core import encryption
from app.core.config import EncryptionSettings


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    settings = EncryptionSettings(
        _env_file=None,
        DB_ENC_KEY=Fernet.generate_key().decode("ascii"),
        OIDC_ENC_KEY=Fernet.generate_key().decode("ascii"),
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    return settings


@pytest.mark.parametrize("purpose", ["db", "oidc"])
@pytest.mark.parametrize("secret", ["", "secret", "Passwort mit Umlauten: äöü 🔑"])
def test_round_trip(purpose, secret):
    token = encryption.encrypt_secret(secret, purpose)
    assert encryption.decrypt_secret(token, purpose) == secret
    assert encryption.encrypt_secret(secret, purpose) != token


def test_wrong_key_and_tampering():
    token = encryption.encrypt_secret("private", "db")
    for value, purpose in ((token, "oidc"), ("!" + token[1:], "db"), ("ü", "db")):
        with pytest.raises(ValueError, match="^Unable to decrypt secret$"):
            encryption.decrypt_secret(value, purpose)


@pytest.mark.parametrize(
    "purpose,field", [("db", "DB_ENC_KEY"), ("oidc", "OIDC_ENC_KEY")]
)
def test_missing_key(settings, purpose, field):
    setattr(settings, field, None)
    for operation in (encryption.encrypt_secret, encryption.decrypt_secret):
        with pytest.raises(ValueError, match="is not configured"):
            operation("private", purpose)


def test_unknown_purpose():
    for operation in (encryption.encrypt_secret, encryption.decrypt_secret):
        with pytest.raises(ValueError, match="purpose must be db or oidc"):
            operation("private", "unknown")

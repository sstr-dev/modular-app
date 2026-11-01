"""Encrypt recoverable secrets with a purpose-specific configured Fernet key."""

from typing import Literal

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_encryption_settings

EncryptionPurpose = Literal["db", "oidc"]


def _cipher(purpose: EncryptionPurpose) -> Fernet:
    if purpose not in ("db", "oidc"):
        raise ValueError("Encryption purpose must be db or oidc")
    settings = get_encryption_settings()
    key = settings.DB_ENC_KEY if purpose == "db" else settings.OIDC_ENC_KEY
    if key is None:
        raise ValueError(f"Encryption key for {purpose} is not configured")
    return Fernet(key.get_secret_value())


def encrypt_db_secret(value: str) -> str:
    """Wrapper for encrypting database secrets."""
    return encrypt_secret(value, "db")


def encrypt_oidc_secret(value: str) -> str:
    """Wrapper for encrypting oidc secrets."""
    return encrypt_secret(value, "oidc")


def decrypt_db_secret(value: str) -> str:
    """Wrapper for decrypt database secrets."""
    return decrypt_secret(value, "db")


def decrypt_oidc_secret(value: str) -> str:
    """Wrapper for decrypt oidc secrets."""
    return decrypt_secret(value, "oidc")


def encrypt_secret(value: str, purpose: EncryptionPurpose) -> str:
    """Return an authenticated, URL-safe token for a UTF-8 secret."""
    return _cipher(purpose).encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str, purpose: EncryptionPurpose) -> str:
    """Recover a secret, rejecting invalid tokens without exposing their contents."""
    cipher = _cipher(purpose)
    try:
        return cipher.decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken, UnicodeError:
        raise ValueError("Unable to decrypt secret") from None

"""Standalone agent settings and private credential storage."""

import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(ValueError):
    """Configuration error whose message contains no user-supplied values."""


class AgentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AGENT_",
        populate_by_name=True,
        env_file=Path(__file__).resolve().parent / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    max_message_bytes: int = Field(default=4 * 1024 * 1024, ge=65536)
    send_timeout_seconds: float = Field(default=30, gt=0)
    transfer_directory: Path = Path(".agent/transfers")
    transfer_chunk_bytes: int = Field(
        default=1024 * 1024, ge=16384, le=16 * 1024 * 1024
    )
    command_concurrency: int = Field(default=4, ge=1, le=64)
    backend_url: str = "http://127.0.0.1:8000/api/v1/agents"
    enrollment_file: Path | None = None
    agent_id: uuid.UUID | None = Field(default=None, validation_alias="AGENT_ID")
    enrollment_token: SecretStr | None = None
    credential_file: Path = Path(".agent/credentials.json")
    cache_file: Path = Path(".agent/cache.sqlite3")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    log_file: Path | None = None
    log_events_file: Path | None = None
    log_console: bool = True
    log_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    log_backup_count: int = Field(default=5, ge=1, le=100)

    @model_validator(mode="after")
    def validate_endpoint(self):
        parts = urlsplit(self.backend_url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ConfigurationError(
                "Backend must be an HTTP(S) URL without credentials or query"
            )
        if self.cache_file.absolute() == self.credential_file.absolute():
            raise ConfigurationError("Cache and credential files must be separate")
        logs = [
            path.resolve() for path in (self.log_file, self.log_events_file) if path
        ]
        protected = {
            path.resolve()
            for path in (self.cache_file, self.credential_file, self.enrollment_file)
            if path
        }
        if len(set(logs)) != len(logs) or protected.intersection(logs):
            raise ConfigurationError(
                "Log files must be separate from each other and agent data"
            )
        if not self.log_console and self.log_file is None:
            raise ConfigurationError(
                "Disabling console logging requires a general log file"
            )
        self.backend_url = self.backend_url.rstrip("/")
        return self


def save_credential(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, delete=False
        ) as handle:
            temporary = handle.name
            os.chmod(temporary, 0o600)
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def read_document(path: Path) -> dict[str, Any]:
    with path.open() as handle:
        raw = handle.read(16385)
    if len(raw) > 16384:
        raise ConfigurationError("Credential document is too large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ConfigurationError("Expected a credential document")
    return data


def load_settings(*, force_enrollment: bool = False, **overrides) -> AgentSettings:
    """CLI > process environment > agent/.env > enrollment/stored values > defaults."""
    settings = AgentSettings(**overrides)
    resolved = settings.model_dump()
    if settings.credential_file.exists() and not force_enrollment:
        stored = read_document(settings.credential_file)
        for name in ("backend_url", "agent_id"):
            if name not in settings.model_fields_set and name in stored:
                resolved[name] = stored[name]
        # A one-time token/file left in .env must not re-enroll on every restart.
        resolved["enrollment_token"] = None
    else:
        if settings.enrollment_file is not None:
            enrollment = read_document(settings.enrollment_file)
            for name in ("backend_url", "agent_id", "enrollment_token"):
                if name not in settings.model_fields_set and name in enrollment:
                    resolved[name] = enrollment[name]
        if resolved["agent_id"] is None or resolved["enrollment_token"] is None:
            raise ConfigurationError(
                "Initial enrollment requires an enrollment file or AGENT_ID and AGENT_ENROLLMENT_TOKEN"
            )
    return AgentSettings(**resolved)

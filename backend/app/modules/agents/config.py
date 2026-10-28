"""Backend-only settings for short-lived agent communication."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator

from app.core.config import ModuleSettings
from app.workers.config import get_settings as get_worker_settings


class AgentCommsSettings(ModuleSettings):
    AGENT_MAX_MESSAGE_BYTES: int = Field(default=4 * 1024 * 1024, ge=65536)
    AGENT_MAX_COMMAND_SECONDS: int = Field(default=86400, ge=5)
    AGENT_SEND_TIMEOUT_SECONDS: float = Field(default=30, gt=0)
    AGENT_COMMS_URL: SecretStr | None = None
    AGENT_COMMS_PREFIX: str = Field(default="modular-app:agents", min_length=1)
    AGENT_COMMS_RETENTION_SECONDS: int = Field(default=900, ge=60, le=86400)
    AGENT_COMMS_LIMIT: int = Field(default=200, ge=1, le=2000)

    @field_validator("AGENT_COMMS_URL")
    @classmethod
    def validate_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value and not value.get_secret_value().startswith(
            ("redis://", "rediss://", "unix://")
        ):
            raise ValueError("AGENT_COMMS_URL must use Redis/Valkey")
        return value

    @property
    def redis_url(self) -> str:
        if self.AGENT_COMMS_URL is not None:
            return self.AGENT_COMMS_URL.get_secret_value()
        return get_worker_settings().tracking_url


@lru_cache
def get_settings() -> AgentCommsSettings:
    return AgentCommsSettings()

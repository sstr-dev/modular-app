"""Broker and expiring worker-monitoring settings shared by API and workers."""

from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator

from app.core.config import ModuleSettings


class WorkerSettings(ModuleSettings):
    WORKER_NAME: str = Field(default="modular@%h", min_length=1, max_length=255)
    WORKER_CONCURRENCY: int = Field(default=1, ge=1)
    WORKER_CONTEXT: str = Field(default="worker", min_length=1, max_length=100)
    CELERY_BROKER_URL: SecretStr = SecretStr("redis://localhost:6379/0")
    WORKER_TRACKING_URL: SecretStr | None = None
    WORKER_TRACKING_PREFIX: str = Field(default="modular-app:workers", min_length=1)
    WORKER_HEARTBEAT_SECONDS: int = Field(default=5, ge=1)
    WORKER_LEASE_SECONDS: int = Field(default=20, ge=3)
    WORKER_RETENTION_SECONDS: int = Field(default=86400, ge=60)
    WORKER_TASK_RETENTION_SECONDS: int = Field(default=86400, ge=60)
    WORKER_TRACKING_LIMIT: int = Field(default=2000, ge=100, le=10000)

    @property
    def tracking_url(self) -> str:
        return (self.WORKER_TRACKING_URL or self.CELERY_BROKER_URL).get_secret_value()

    @model_validator(mode="after")
    def validate_tracking(self) -> Self:
        if not self.tracking_url.startswith(("redis://", "rediss://", "unix://")):
            raise ValueError("Set WORKER_TRACKING_URL to a Redis/Valkey URL")
        if self.WORKER_LEASE_SECONDS < self.WORKER_HEARTBEAT_SECONDS * 3:
            raise ValueError("Worker lease must span at least three heartbeats")
        if self.WORKER_RETENTION_SECONDS <= self.WORKER_LEASE_SECONDS:
            raise ValueError("Worker retention must exceed the lease")
        return self


@lru_cache
def get_settings() -> WorkerSettings:
    return WorkerSettings()

"""Shared configuration for API, workers, agents and migration commands."""

from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read environment variables before optional local .env values."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    environment: str = Field(default="development", validation_alias="APP_ENV")
    container_command: tuple[str, ...] = Field(default=("docker",), min_length=1)
    compose_command: tuple[str, ...] = Field(default=("docker", "compose"), min_length=1)
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    webapps_root: Path = Path("./data/webapps")
    database_url: str = "sqlite+aiosqlite:///./data/app.db"
    task_tracking_backend: Literal["redis", "database"] = "redis"
    task_tracking_url: str = "redis://127.0.0.1:6379/4"
    task_tracking_prefix: str = "app.tasks.v1"
    task_tracking_ttl_seconds: int = Field(default=604800, ge=3600)
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"
    events_url: str = "redis://127.0.0.1:6379/2"
    events_enabled: bool = True
    agent_url: str = "ws://127.0.0.1:8000/ws"
    agent_name: str = "example-agent"
    worker_registry_enabled: bool = True
    worker_metadata_persist: bool = False
    worker_metadata: dict[str, str] = Field(default_factory=dict)
    worker_registry_url: str = "redis://127.0.0.1:6379/3"
    worker_registry_prefix: str = "app.workers.v1"
    worker_name: str = "modular@%h"
    worker_heartbeat_seconds: int = Field(default=5, ge=1)
    worker_ttl_seconds: int = Field(default=20, ge=3)
    worker_retention_seconds: int = Field(default=86400, ge=60)
    worker_concurrency: int = Field(default=1, ge=1, le=32)
    worker_context: Literal["worker", "flask", "fastapi"] = "worker"
    worker_queues: tuple[str, ...] = ("celery",)
    worker_tasks: tuple[str, ...] | None = None
    task_routes: dict[str, dict[str, str]] = {}
    flask_proxy_prefix: bool = False
    auto_migrate: bool = False
    modules: tuple[str, ...] = Field(
        default=("app.modules.tasks.module", "app.modules.webapps.module"),
        validation_alias="APP_MODULES",
    )
    schema_modules: tuple[str, ...] = ("app.modules.tasks.module",)
    serve_frontend: bool = True
    menu_sort: Literal["manual", "name"] = "manual"
    menu_order: dict[str, int] = Field(default_factory=dict)
    mount_flask: bool = True
    flask_host: str = "127.0.0.1"
    flask_port: int = Field(default=8001, ge=1, le=65535)
    websocket_max_bytes: int = Field(default=16384, ge=1024)
    websocket_send_timeout: float = Field(default=5.0, gt=0)
    agent_heartbeat_seconds: float = Field(default=15.0, gt=0)
    agent_backoff_max: float = Field(default=30.0, ge=1)

    @model_validator(mode="after")
    def validate_worker_timeouts(self) -> Self:
        """Leave room for missed heartbeats and retain metadata longer than its lease."""
        if any(
            not argument.strip()
            for command in (self.container_command, self.compose_command)
            for argument in command
        ):
            raise ValueError("Container command arguments must not be empty")
        if self.worker_ttl_seconds < self.worker_heartbeat_seconds * 3:
            raise ValueError("Worker TTL must be at least three heartbeat intervals")
        if self.worker_retention_seconds <= self.worker_ttl_seconds:
            raise ValueError("Worker retention must exceed worker TTL")
        return self

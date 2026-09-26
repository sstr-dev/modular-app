"""Worker identity, expiring presence and public status contracts."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class WorkerState(StrEnum):
    """Presence is an observation, not a guarantee that a task can be scheduled."""

    IDLE = "IDLE"
    BUSY = "BUSY"
    OFFLINE = "OFFLINE"


class WorkerIdentity(BaseModel):
    """Identify one worker process lifetime, even when its hostname is reused."""

    id: UUID
    name: str = Field(min_length=1, max_length=255)


class WorkerStatus(WorkerIdentity):
    """Retain metadata after a short heartbeat lease expires."""

    state: WorkerState
    started_at: datetime
    last_seen: datetime
    concurrency: int
    active_tasks: int = 0
    modules: tuple[str, ...] = ()
    task_types: tuple[str, ...] = ()
    queues: tuple[str, ...] = ()
    execution_context: Literal["worker", "flask", "fastapi"] = "worker"
    heartbeat_seconds: int | None = None
    lease_ttl_seconds: int | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class WorkerPage(BaseModel):
    """Newest worker instances matching the requested presence filter."""

    items: list[WorkerStatus]
    limit: int

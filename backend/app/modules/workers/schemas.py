"""Payload-free monitoring contracts; records expire in Redis/Valkey."""

from typing import Literal

from pydantic import Field

from app.core.schemas import Schema

TaskState = Literal[
    "queued",
    "reserved",
    "scheduled",
    "active",
    "retrying",
    "succeeded",
    "failed",
    "cancelled",
    "unknown",
]


class WorkerTask(Schema):
    id: str
    name: str
    state: TaskState
    worker_id: str | None = None
    worker_name: str | None = None
    eta: str | None = None
    created_at: float
    updated_at: float
    started_at: float | None = None
    finished_at: float | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    attempt: int = 0
    cancel_requested: bool = False
    error: str | None = None
    retry_at: float | None = None


class WorkerPublic(Schema):
    id: str
    name: str
    state: Literal["idle", "busy", "offline"]
    started_at: float
    last_seen: float
    concurrency: int
    active_tasks: int
    processed: int
    queues: list[str]
    task_types: list[str]


class WorkersPublic(Schema):
    observed_at: float
    workers: list[WorkerPublic]
    events_url: str
    retention_seconds: int


class WorkerTasksPublic(Schema):
    data: list[WorkerTask]
    count: int
    retention_seconds: int


class RevokeTask(Schema):
    # Optional for broker-queued tasks which have not been assigned a worker.
    worker: str | None = Field(default=None, max_length=255)
    task_id: str = Field(min_length=1, max_length=255)

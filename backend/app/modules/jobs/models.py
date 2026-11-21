from time import time
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, Column
from sqlmodel import Field

from app.core.models import ORMModel


class Job(ORMModel, table=True):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'retrying', 'succeeded', 'failed')",
            name="ck_jobs_status",
        ),
    )

    id: str = Field(
        default_factory=lambda: uuid4().hex, primary_key=True, max_length=32
    )
    handler: str = Field(max_length=100)
    payload: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    schedule_id: str | None = Field(default=None, max_length=32, index=True)
    result: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    actor: str | None = Field(default=None, max_length=200)
    status: str = Field(default="queued", max_length=16, index=True)
    attempts: int = 0
    max_attempts: int = 3
    created_at: float = Field(default_factory=time)
    started_at: float | None = None
    finished_at: float | None = None
    retry_at: float | None = None
    error: str | None = Field(default=None, max_length=2000)


class EventRule(ORMModel, table=True):
    __tablename__ = "event_rules"

    id: str = Field(
        default_factory=lambda: uuid4().hex, primary_key=True, max_length=32
    )
    name: str = Field(max_length=200)
    event: str = Field(max_length=100, index=True)
    enabled: bool = True
    conditions: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    handler: str = Field(max_length=100)
    config: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    max_attempts: int = 3


class JobSchedule(ORMModel, table=True):
    __tablename__ = "job_schedules"
    __table_args__ = (
        CheckConstraint("interval_seconds >= 60", name="ck_schedule_interval"),
    )

    id: str = Field(
        default_factory=lambda: uuid4().hex, primary_key=True, max_length=32
    )
    name: str = Field(max_length=200)
    handler: str = Field(max_length=100)
    payload: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    enabled: bool = True
    interval_seconds: int = 86400
    next_run_at: float = Field(index=True)
    revision: int = 1
    max_attempts: int = 3
    last_job_id: str | None = Field(default=None, max_length=32)

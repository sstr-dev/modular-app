"""Persistence model; public API schemas live separately."""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import JSON, DateTime, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


def utc_now() -> datetime:
    """Produce timezone-aware timestamps before dialect-specific serialization."""
    return datetime.now(UTC)


class TaskRecord(Base):
    """Durable application task state, independent of expiring Celery results."""

    __tablename__ = "task_records"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    celery_task_id: Mapped[str] = mapped_column(String(36), unique=True)
    task_type: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    payload: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON, nullable=True)

    progress: Mapped[int | None] = mapped_column(Integer, nullable=True)

    worker_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    worker_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

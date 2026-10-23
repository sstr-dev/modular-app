from sqlalchemy import CheckConstraint
from sqlmodel import Field

from app.core.models import ORMModel


class ApplicationRecord(ORMModel, table=True):
    """Catalog metadata, installation configuration, and active release of an app."""

    __tablename__ = "applications"

    id: str = Field(primary_key=True, max_length=64)
    name: str = Field(max_length=100)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="Apps", max_length=100)
    icon: str = Field(default="", max_length=100)
    is_enabled: bool = True
    sort_order: int = 0
    url: str = Field(default="", max_length=2048)
    homepage: str = Field(default="", max_length=2048)
    embedded: bool = True
    trusted_content: bool = False
    frame_maximized: bool = False
    public_access: bool = False
    entrypoint: str = Field(default="index.html", max_length=200)

    install_method: str = Field(max_length=32)
    repository: str = Field(default="", max_length=200)
    asset_pattern: str = Field(default="", max_length=200)
    strip_directory: str = Field(default="", max_length=200)
    entry_pattern: str = Field(default="", max_length=200)
    check_interval: float = 86400
    revision: int = 1

    current_generation: str | None = Field(default=None, max_length=32)
    previous_generation: str | None = Field(default=None, max_length=32)
    version: str | None = Field(default=None, max_length=255)
    backup_version: str | None = Field(default=None, max_length=255)
    latest_version: str | None = Field(default=None, max_length=255)
    last_check: float | None = None
    last_update: float | None = None
    error: str | None = Field(default=None, max_length=2000)


class ApplicationJob(ORMModel, table=True):
    """Persistent task history; a unique active slot serializes work per app."""

    __tablename__ = "application_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_application_jobs_status",
        ),
        CheckConstraint(
            "operation IN ('install', 'update', 'check', 'rollback')",
            name="ck_application_jobs_operation",
        ),
        CheckConstraint(
            "(status IN ('queued', 'running') AND active_application_id IS NOT NULL "
            "AND active_application_id = application_id) OR "
            "(status IN ('succeeded', 'failed') AND active_application_id IS NULL)",
            name="ck_application_jobs_active_slot",
        ),
    )

    id: str = Field(primary_key=True, max_length=32)
    application_id: str = Field(
        foreign_key="applications.id", index=True, max_length=64
    )
    active_application_id: str | None = Field(default=None, unique=True, max_length=64)
    operation: str = Field(max_length=16)
    status: str = Field(default="queued", max_length=16)
    task_id: str = Field(max_length=32)
    application_revision: int
    archive_name: str | None = Field(default=None, max_length=36)
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = Field(default=None, max_length=2000)

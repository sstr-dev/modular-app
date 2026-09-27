"""Shared application catalog referenced by navigation and installation services."""

from sqlalchemy import Boolean, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class ApplicationRecord(Base):
    """One authoritative record for an app's configuration and active release."""

    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(2000), default="")
    category: Mapped[str] = mapped_column(String(100), default="Apps")
    url: Mapped[str] = mapped_column(String(2048), default="")
    homepage: Mapped[str] = mapped_column(String(2048), default="")
    embedded: Mapped[bool] = mapped_column(Boolean, default=True)
    install_method: Mapped[str] = mapped_column(String(32))
    repository: Mapped[str] = mapped_column(String(200), default="")
    asset_pattern: Mapped[str] = mapped_column(String(200), default="")
    strip_directory: Mapped[str] = mapped_column(String(200), default="")
    entry_pattern: Mapped[str] = mapped_column(String(200), default="")
    check_interval: Mapped[float] = mapped_column(Float, default=86400)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    current_generation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    previous_generation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    backup_version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    latest_version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_check: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_update: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)

"""Persistent custom navigation, independent of runtime feature modules."""

from uuid import UUID

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class MenuLink(Base):
    """An operator-managed link displayed alongside module navigation."""

    __tablename__ = "menu_links"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(2048))
    group: Mapped[str | None] = mapped_column(String(100), nullable=True)
    position: Mapped[int] = mapped_column(Integer)
    embedded: Mapped[bool] = mapped_column(Boolean)
    enabled: Mapped[bool] = mapped_column(Boolean)
    icon: Mapped[str | None] = mapped_column(String(32), nullable=True)
    icon_only: Mapped[bool] = mapped_column(Boolean, default=False)

    application_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("applications.id", ondelete="RESTRICT"), nullable=True, index=True
    )


class MenuOrdering(Base):
    """Shared navigation preferences; the editor owns the singleton row with id 1."""

    __tablename__ = "menu_ordering"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16))
    priorities: Mapped[dict[str, int]] = mapped_column(JSON)

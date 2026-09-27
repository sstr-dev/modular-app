"""Persistent custom navigation, independent of runtime feature modules."""

from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, Integer, String, Uuid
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

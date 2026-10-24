from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import JSON, Column, DateTime
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class PluginSettings(ORMModel, table=True):
    """Persistent desired state; runtime instances and manifests remain in code."""

    __tablename__ = "plugin"

    id: str = Field(primary_key=True, max_length=64)
    enabled: bool = False
    show_in_nav: bool = False
    config: dict[str, JsonValue] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

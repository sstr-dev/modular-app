import uuid
from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, Text
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class Printer(ORMModel, table=True):
    __tablename__ = "printer"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: int = 1
    name: str = Field(max_length=128)
    provider: str = Field(max_length=64)
    provider_variant: str | None = Field(default=None, max_length=128)
    provider_parms: dict = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    model: str | None = Field(default=None, max_length=256)
    notes: str = Field(default="", sa_column=Column(Text, nullable=False))
    group: str | None = Field(default=None, max_length=128, index=True)
    detected_model: str | None = Field(default=None, max_length=256)
    detected_name: str | None = Field(default=None, max_length=256)
    detected_version: str | None = Field(default=None, max_length=256)
    detected_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

"""Persistent identities and desired/reported agent configuration."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, Text
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class Agent(ORMModel, table=True):
    __tablename__ = "agent"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=128)
    agent_type: str = Field(default="generic", max_length=64)
    enabled: bool = True
    enrollment_hash: str | None = Field(default=None, max_length=64)
    enrollment_expires_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    credential_hash: str | None = Field(default=None, max_length=64)
    access_hash: str | None = Field(default=None, max_length=64)
    access_expires_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    session_id: uuid.UUID | None = None
    config_revision: int = 1
    applied_revision: int = 0
    configuration: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    capabilities: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    # Reported by the agent in its hello message; None for older agents.
    agent_version: str | None = Field(default=None, max_length=64)
    config_error: str | None = Field(default=None, sa_column=Column(Text))
    last_seen_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )

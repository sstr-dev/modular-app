"""Validated version-one WebSocket envelopes for clients and agents."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.events.bus import TaskChanged


class MessageType(StrEnum):
    """Stable message types; clients cannot publish server-side task events."""

    HELLO = "hello"
    PING = "ping"
    PONG = "pong"
    WELCOME = "welcome"
    ERROR = "error"
    EVENT = "event"


class ClientEnvelope(BaseModel):
    """Reject unknown message kinds and oversized identity fields."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    type: Literal[MessageType.HELLO, MessageType.PING]
    request_id: UUID | None = None
    agent_name: str | None = Field(default=None, min_length=1, max_length=100)


class ServerEnvelope(BaseModel):
    """Uniform response and notification envelope."""

    version: Literal[1] = 1
    type: MessageType
    request_id: UUID | None = None
    message: str | None = None
    event: TaskChanged | None = None

"""Example domain events emitted after successful operations.

Attach the bus to session.info['event_bus'] for service calls outside HTTP.
These notifications are best-effort: handler failures cannot undo a committed
operation. Use durable jobs/outbox delivery for mandatory external effects.
"""

import logging
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus

logger = logging.getLogger(__name__)


class DomainEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    occurred_at: datetime = Field(default_factory=get_datetime_utc)


class UserLoggedIn(DomainEvent):
    user_id: UUID
    method: str = "password"


class ApplicationCreated(DomainEvent):
    app_id: str


class ApiKeyCreated(DomainEvent):
    api_key_id: int
    user_id: UUID


class UserUpdated(DomainEvent):
    user_id: UUID
    changed_fields: tuple[str, ...]


class AgentEvent(DomainEvent):
    agent_id: UUID
    agent_type: str


class AgentConfigUpdated(AgentEvent):
    revision: int


class AgentCommandSent(AgentEvent):
    command_id: UUID
    topic: str
    instance_id: UUID | None = None


class AgentDataReceived(AgentEvent):
    message_id: UUID
    message_type: str
    topic: str | None = None
    instance_id: UUID | None = None
    command_id: UUID | None = None
    status: str | None = None
    payload: dict[str, JsonValue]


EVENTS = {
    "agents.config_updated": AgentConfigUpdated,
    "agents.command_sent": AgentCommandSent,
    "agents.data_received": AgentDataReceived,
    "auth.login_succeeded": UserLoggedIn,
    "apps.created": ApplicationCreated,
    "api_keys.created": ApiKeyCreated,
    "users.updated": UserUpdated,
}


def register_events(bus: EventBus) -> None:
    """Declare the event names and their validated data contracts."""
    for name, schema in EVENTS.items():
        bus.register(name, schema)


async def publish(
    session: AsyncSession,
    event: str,
    data: DomainEvent,
    caller: str | None = None,
    *,
    callerobject: object | None = None,
) -> None:
    bus = session.info.get("event_bus")
    if bus is None:
        return
    try:
        await bus.emit(event, data, caller=caller, callerobject=callerobject)
    except Exception:
        # Do not log exception text: third-party handlers might include secrets.
        logger.error("Domain event handler failed: %s", event)

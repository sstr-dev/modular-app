"""Example receivers for in-process domain events.

Replace/extend receive_event with application-specific notification behavior.
caller identifies the emitting module/plugin; it is not an authenticated actor.
No email or webhook is sent by this example.
"""

import logging

from pydantic import BaseModel

from app.core.domain_events import EVENTS
from app.core.event_bus import EventBus, EventData, EventScope

logger = logging.getLogger(__name__)


def receive_event(event: str, data: EventData, caller: str | None = None) -> None:
    """Receive the event name, validated data object, and optional source label."""
    logger.info(
        "Domain event: %s",
        event,
        extra={
            "event_name": event,
            "event_payload": data.model_dump(mode="json")
            if isinstance(data, BaseModel)
            else data,
            "event_caller": caller,
        },
    )


def register_event_handlers(bus: EventBus) -> EventScope:
    scope = bus.scope()
    for event in EVENTS:
        # Agent traffic can be frequent and contain device payloads. Opt in explicitly.
        if event.startswith("agents."):
            continue
        scope.subscribe(event, receive_event)
    return scope

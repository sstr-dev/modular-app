"""Filtered subscriptions to existing process-local agent domain events."""

import inspect
from collections.abc import Callable

from app.core.domain_events import EVENTS, AgentEvent
from app.core.event_bus import EventData, EventScope, Handler


def subscribe(
    scope: EventScope,
    event: str,
    handler: Handler,
    *,
    agent_type: str | None = None,
    message_type: str | None = None,
) -> Callable[[], None]:
    """Subscribe by event name, optionally restricting agent and message types.

    Handlers receive (event, validated_data, caller). These filters are routing,
    not authorization; service permissions must be checked separately.
    """
    if event not in EVENTS or not issubclass(EVENTS[event], AgentEvent):
        raise ValueError("Unknown agent domain event")
    if message_type is not None and event != "agents.data_received":
        raise ValueError("Message type applies only to received data")

    async def receive(name: str, data: EventData, caller: str | None = None) -> None:
        if agent_type is not None and getattr(data, "agent_type", None) != agent_type:
            return
        if (
            message_type is not None
            and getattr(data, "message_type", None) != message_type
        ):
            return
        result = handler(name, data, caller)
        if inspect.isawaitable(result):
            await result

    return scope.subscribe(event, receive)

"""Best-effort Valkey Pub/Sub bridge; task records provide durable recovery."""

import asyncio
import logging
from typing import Protocol

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.events.bus import EventBus, TaskChanged

EVENT_CHANNEL = "app.events.v1"
logger = logging.getLogger(__name__)


class EventPublisher(Protocol):
    """Allow worker services to publish without a dependency on Valkey."""

    async def publish(self, event: TaskChanged) -> None:
        """Notify observers after a committed transition."""
        ...


class ValkeyEvents:
    """Bridge task notifications between processes using best-effort Pub/Sub.

    Args:
        url: Redis-compatible connection URL for the event transport.

    Usage:
        Await publish() after committing state. Run listen(bus) as a background
        task in receiving processes; cancel it and await close() during shutdown.
        Missed events are not replayed; retrieve authoritative task state instead.
    """

    def __init__(self, url: str) -> None:
        self.client = Redis.from_url(url, decode_responses=True, socket_connect_timeout=3)

    async def publish(self, event: TaskChanged) -> None:
        """Publish a serialized TaskChanged notification with a three-second timeout.

        Args:
            event: Persisted state notification to send on the shared event channel.

        Transport errors and timeouts are logged and suppressed, so notification
        failure does not fail an already completed business operation.
        """
        try:
            async with asyncio.timeout(3):
                await self.client.publish(EVENT_CHANNEL, event.model_dump_json())
        except RedisError, TimeoutError:
            logger.warning("event_publish_unavailable")

    async def listen(self, bus: EventBus) -> None:
        """Forward valid remote task notifications until cancelled.

        Args:
            bus: Local event bus whose subscribers receive each validated event.

        Invalid payloads are logged and skipped. Redis errors trigger reconnects
        with backoff up to 30 seconds. Subscriber failures propagate; cancellation
        closes the Pub/Sub subscription. This coroutine has no normal return.
        """
        delay = 1.0
        while True:
            try:
                async with self.client.pubsub() as subscription:
                    await subscription.subscribe(EVENT_CHANNEL)
                    async for message in subscription.listen():
                        if message["type"] != "message":
                            continue
                        try:
                            event = TaskChanged.model_validate_json(message["data"])
                        except ValidationError:
                            logger.warning("invalid_internal_event")
                            continue
                        await bus.publish(event)
                        delay = 1.0
            except RedisError:
                logger.warning("event_subscription_unavailable")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def close(self) -> None:
        """Release pooled sockets before the owning loop shuts down."""
        await self.client.aclose()

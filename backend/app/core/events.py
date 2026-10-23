"""Payload-free Redis Pub/Sub invalidations; readers reload authoritative state.

Each subscriber owns its connection. No global loop-bound clients or persisted
messages; reconnecting subscribers must refresh their snapshots.
"""

from collections.abc import AsyncGenerator
from time import monotonic

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff


async def subscribe(url: str, channel: str) -> AsyncGenerator[str | None]:
    """Yield change topics or heartbeat ticks; bound streams to 60s for reauth."""
    async with Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
        retry=Retry(NoBackoff(), 0),
    ) as client:
        async with client.pubsub() as subscription:
            await subscription.subscribe(channel)
            yield "ready"
            deadline = monotonic() + 60
            while monotonic() < deadline:
                message = await subscription.get_message(
                    ignore_subscribe_messages=True,
                    timeout=1,
                )
                if message and message["type"] == "message":
                    if message["data"] in {"worker.changed", "task.changed"}:
                        yield message["data"]
                else:
                    yield None

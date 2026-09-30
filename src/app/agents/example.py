"""External agent using only the public WebSocket contract, never persistence."""

import asyncio
import logging
import random
import signal
from uuid import uuid4

from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from app.api.websocket.schemas import ClientEnvelope, MessageType, ServerEnvelope
from app.config.settings import Settings
from app.core.logging.setup import configure_logging

logger = logging.getLogger(__name__)


class ExampleAgent:
    """Reconnect with bounded exponential backoff and cancellable heartbeats."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def run(self) -> None:
        """Keep serving until cancellation; all socket contexts close on shutdown."""
        delay = 1.0
        while True:
            try:
                async with connect(
                    self.settings.agent_url,
                    additional_headers={"Authorization": f"Bearer {self.settings.agent_api_key}"}
                    if self.settings.agent_api_key else None,
                    open_timeout=5,
                    close_timeout=3,
                    max_size=self.settings.websocket_max_bytes,
                ) as websocket:
                    await websocket.send(
                        ClientEnvelope(
                            type=MessageType.HELLO,
                            agent_name=self.settings.agent_name,
                        ).model_dump_json()
                    )
                    welcome = ServerEnvelope.model_validate_json(
                        await asyncio.wait_for(websocket.recv(), timeout=5)
                    )
                    if welcome.type != MessageType.WELCOME:
                        raise ValueError("Unexpected handshake")
                    logger.info("agent_connected")
                    delay = 1.0
                    while True:
                        try:
                            raw = await asyncio.wait_for(
                                websocket.recv(), timeout=self.settings.agent_heartbeat_seconds
                            )
                        except TimeoutError:
                            await websocket.send(
                                ClientEnvelope(
                                    type=MessageType.PING,
                                    request_id=uuid4(),
                                ).model_dump_json()
                            )
                            continue
                        envelope = ServerEnvelope.model_validate_json(raw)
                        if envelope.event:
                            logger.info(
                                "agent_task_event", extra={"task_id": str(envelope.event.task_id)}
                            )
            except OSError, WebSocketException, TimeoutError, ValidationError, ValueError:
                logger.warning("agent_reconnecting")
                await asyncio.sleep(
                    min(delay + random.uniform(0, 0.5), self.settings.agent_backoff_max)
                )
                delay = min(delay * 2, self.settings.agent_backoff_max)


async def run_agent(settings: Settings) -> None:
    """Convert termination signals into cancellation, including during reconnect waits."""
    task = asyncio.create_task(ExampleAgent(settings).run())
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        logger.info("agent_stopped")


def main() -> None:
    """Load agent configuration at process startup."""
    configure_logging()
    asyncio.run(run_agent(Settings()))


if __name__ == "__main__":
    main()

"""Own application-local connections and serialize concurrent sends."""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.api.websocket.schemas import MessageType, ServerEnvelope
from app.core.events.bus import TaskChanged

logger = logging.getLogger(__name__)


@dataclass(eq=False)
class Connection:
    """Protect each socket from overlapping heartbeat and broadcast writes."""

    websocket: WebSocket
    jsonrpc: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ConnectionManager:
    """Bound slow sends and remove disconnected peers without interrupting others."""

    def __init__(self, send_timeout: float) -> None:
        self._connections: set[Connection] = set()
        self.send_timeout = send_timeout

    async def connect(self, websocket: WebSocket) -> Connection:
        """Accept a peer and register it for typed task notifications."""
        await websocket.accept()
        connection = Connection(websocket, jsonrpc=websocket.url.path.endswith("/websocket"))
        self._connections.add(connection)
        return connection

    def disconnect(self, connection: Connection) -> None:
        """Remove a peer idempotently during normal or failed shutdown."""
        self._connections.discard(connection)

    async def send(self, connection: Connection, envelope: ServerEnvelope) -> None:
        """Serialize the envelope with a bounded lock and network wait."""
        async with asyncio.timeout(self.send_timeout), connection.lock:
            await connection.websocket.send_text(envelope.model_dump_json())

    async def send_json(self, connection: Connection, message: Any) -> None:
        """Serialize RPC responses through the same per-socket send lock."""
        async with asyncio.timeout(self.send_timeout), connection.lock:
            await connection.websocket.send_json(message)

    async def _notify(self, connection: Connection, envelope: ServerEnvelope) -> None:
        try:
            # Revalidate at delivery time: logout and role changes affect existing sockets.
            if "principal" in getattr(connection.websocket, "scope", {}):
                from app.api.fastapi.auth import authenticated

                identity = await authenticated(connection.websocket)
                if identity is None:
                    await connection.websocket.close(code=1008)
                    self.disconnect(connection)
                    return
                if not identity.allows("module:tasks:read"):
                    return
            if connection.jsonrpc:
                await self.send_json(
                    connection,
                    {
                        "jsonrpc": "2.0",
                        "method": "notify_task_changed",
                        "params": [
                            envelope.event.model_dump(mode="json") if envelope.event else {}
                        ],
                    },
                )
            else:
                await self.send(connection, envelope)
        except WebSocketDisconnect, OSError, RuntimeError, TimeoutError:
            self.disconnect(connection)
            logger.info("websocket_peer_removed")

    async def broadcast(self, event: TaskChanged) -> None:
        """Notify all peers concurrently so one slow connection cannot block all others."""
        envelope = ServerEnvelope(type=MessageType.EVENT, event=event)
        await asyncio.gather(*(self._notify(peer, envelope) for peer in tuple(self._connections)))

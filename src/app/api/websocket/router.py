"""Public WebSocket endpoint sharing the same protocol with external agents."""

import json
import logging

from fastapi import APIRouter, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.api.websocket.schemas import ClientEnvelope, MessageType, ServerEnvelope
from app.core.lifecycle.container import get_container

logger = logging.getLogger(__name__)


def create_router() -> APIRouter:
    """Build routes without opening sockets or initializing application state."""
    router = APIRouter()

    @router.websocket("/websocket")
    @router.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        container = get_container(websocket.app)
        manager = container.connections
        connection = await manager.connect(websocket)
        try:
            while True:
                frame = await websocket.receive()
                if frame["type"] == "websocket.disconnect":
                    return
                if frame.get("text") is None:
                    await websocket.close(code=1003)
                    return
                text = str(frame["text"])
                if len(text.encode("utf-8")) > container.settings.websocket_max_bytes:
                    await websocket.close(code=1009)
                    return
                try:
                    message = json.loads(text)
                except ValueError:
                    message = None
                rpc_message = (
                    connection.jsonrpc
                    or isinstance(message, list)
                    or (isinstance(message, dict) and ("jsonrpc" in message or "method" in message))
                )
                if rpc_message:
                    connection.jsonrpc = True
                    response = await websocket.app.state.rpc.dispatch(websocket, text)
                    if response is not None:
                        await manager.send_json(connection, response)
                    continue
                try:
                    envelope = ClientEnvelope.model_validate_json(text)
                except ValidationError:
                    logger.info("websocket_invalid_message")
                    await manager.send(
                        connection,
                        ServerEnvelope(type=MessageType.ERROR, message="Invalid message envelope"),
                    )
                    continue
                response_type = (
                    MessageType.WELCOME if envelope.type == MessageType.HELLO else MessageType.PONG
                )
                await manager.send(
                    connection, ServerEnvelope(type=response_type, request_id=envelope.request_id)
                )
        except WebSocketDisconnect, OSError, RuntimeError, TimeoutError:
            logger.info("websocket_disconnected")
        finally:
            manager.disconnect(connection)

    return router

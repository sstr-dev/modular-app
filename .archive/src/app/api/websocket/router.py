"""Public WebSocket endpoint sharing the same protocol with external agents."""

import json
import logging

from fastapi import APIRouter, WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.api.fastapi.auth import authenticated, same_origin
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
        if container.settings.auth_enabled:
            identity = await authenticated(websocket)
            if identity is None or (
                (identity.kind != "key" or websocket.headers.get("origin"))
                and not same_origin(websocket, container.settings)
            ):
                await websocket.close(code=1008)
                return
            websocket.scope["principal"] = identity
        manager = container.connections
        connection = await manager.connect(websocket)
        try:
            while True:
                frame = await websocket.receive()
                if frame["type"] == "websocket.disconnect":
                    return
                if container.settings.auth_enabled:
                    identity = await authenticated(websocket)
                    if identity is None:
                        await websocket.close(code=1008)
                        return
                    websocket.scope["principal"] = identity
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

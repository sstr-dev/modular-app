"""Opt-in JSON-RPC dispatch to validated, application-local message handlers."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

from fastapi import WebSocket, routing
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute
from pydantic import BaseModel, ValidationError

from app.core.auth.policy import route_permission
from app.core.auth.service import Principal

logger = logging.getLogger(__name__)


class RpcError(Exception):
    """Public JSON-RPC error with optional structured HTTP validation details."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        self.code, self.message, self.data = code, message, data


@dataclass(frozen=True)
class RpcBinding:
    """Explicit input contract and handler; the socket carries caller context."""

    params: type[BaseModel]
    handler: Callable[[WebSocket, Any], Awaitable[Any]]


def websocket_handler(
    params: type[BaseModel], handler: Callable[[WebSocket, Any], Awaitable[Any]]
) -> Callable[[Any], Any]:
    """Attach an internal RPC adapter to an opted-in router endpoint."""

    def decorate(endpoint: Any) -> Any:
        endpoint.websocket_binding = RpcBinding(params, handler)
        return endpoint

    return decorate


class RpcRegistry:
    """Discover flagged routes and invoke only their explicit internal adapters."""

    def __init__(self, routes: list[Any], modules: list[str]) -> None:
        self.modules = modules
        self.methods: dict[str, APIRoute] = {}
        contexts = getattr(routing, "iter_route_contexts", None)
        for route in contexts(routes) if contexts is not None else routes:
            if not isinstance(getattr(route, "original_route", route), APIRoute):
                continue
            name = (route.openapi_extra or {}).get("x-websocket-method")
            if name is None:
                continue
            if not isinstance(name, str) or not name or name.startswith("rpc."):
                raise ValueError("Invalid WebSocket method name")
            if name in self.methods or len(route.methods) != 1:
                raise ValueError(f"Duplicate or ambiguous WebSocket method: {name}")
            if not isinstance(getattr(route.endpoint, "websocket_binding", None), RpcBinding):
                raise ValueError(f"WebSocket method {name} needs an internal handler")
            self.methods[name] = cast(APIRoute, route)

    def discover(self, principal: Principal | None = None) -> dict[str, Any]:
        """Describe enabled modules and their opt-in callable methods."""
        return {
            "modules": self.modules,
            "methods": [
                {
                    "name": name,
                    "path": route.path,
                    "http_method": next(iter(route.methods)),
                    "description": route.description,
                    "input_schema": cast(
                        Any, route.endpoint
                    ).websocket_binding.params.model_json_schema(),
                    "params": {
                        kind: [field.alias for field in fields]
                        for kind, fields in (
                            ("path", route.dependant.path_params),
                            ("query", route.dependant.query_params),
                            ("body", route.dependant.body_params),
                        )
                    },
                }
                for name, route in self.methods.items()
                if principal is None or principal.allows(route_permission(route) or "auth:manage")
            ],
            "discovery_method": "rpc.discover",
        }

    async def invoke(self, websocket: WebSocket, name: str, params: dict[str, Any]) -> Any:
        identity = websocket.scope.get("principal")
        if isinstance(identity, Principal):
            from app.api.fastapi.auth import authenticated

            identity = await authenticated(websocket)
            if identity is None:
                raise RpcError(-32001, "Authentication required")
            websocket.scope["principal"] = identity
        if name == "rpc.discover":
            if params:
                raise RpcError(-32602, "Discovery takes no parameters")
            return self.discover(identity if isinstance(identity, Principal) else None)
        route = self.methods.get(name)
        if route is None:
            raise RpcError(-32601, "Method not found")
        if isinstance(identity, Principal) and (
            not identity.allows(route_permission(route) or "auth:manage")
            or (identity.kind == "guest" and not (route.methods or set()) <= {"GET", "HEAD"})
        ):
            raise RpcError(-32003, "Permission denied")
        binding: RpcBinding = cast(Any, route.endpoint).websocket_binding
        try:
            validated = binding.params.model_validate(params)
        except ValidationError as error:
            raise RpcError(
                -32602,
                "Invalid parameters",
                error.errors(include_input=False, include_context=False, include_url=False),
            ) from error
        result = await binding.handler(websocket, validated)
        return jsonable_encoder(result)

    async def handle(self, websocket: WebSocket, message: Any) -> dict[str, Any] | None:
        valid = (
            isinstance(message, dict)
            and message.get("jsonrpc") == "2.0"
            and isinstance(message.get("method"), str)
            and ("id" not in message or message["id"] is None or type(message["id"]) in (str, int))
        )
        identifier = message.get("id") if valid else None
        notification = valid and "id" not in message
        try:
            if not valid:
                raise RpcError(-32600, "Invalid Request")
            params = message.get("params", {})
            if not isinstance(params, dict):
                raise RpcError(-32602, "Use named parameters")
            result = await self.invoke(websocket, message["method"], params)
            return None if notification else {"jsonrpc": "2.0", "id": identifier, "result": result}
        except RpcError as error:
            details: dict[str, Any] = {"code": error.code, "message": error.message}
            if error.data is not None:
                details["data"] = error.data
        except Exception:
            logger.exception("websocket_rpc_failed")
            details = {"code": -32603, "message": "Internal error"}
        return None if notification else {"jsonrpc": "2.0", "id": identifier, "error": details}

    async def dispatch(self, websocket: WebSocket, text: str) -> Any:
        """Handle requests, notifications and nonempty batches sequentially."""
        try:
            message = json.loads(text)
        except ValueError:
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        if isinstance(message, list) and message:
            replies = []
            for item in message:
                reply = await self.handle(websocket, item)
                if reply is not None:
                    replies.append(reply)
            return replies or None
        return await self.handle(websocket, message)

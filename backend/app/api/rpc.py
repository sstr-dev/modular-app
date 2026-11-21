"""JSON-RPC 2.0 over WebSocket; explicit methods and connection-scoped streams."""

import asyncio
import json
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.exceptions import RedisError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.database import SessionFactory
from app.modules.auth.dependencies import get_current_user
from app.modules.rbac.service import get_user_permission_keys
from app.modules.users.models import User

router = APIRouter()
logger = logging.getLogger(__name__)


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Params):
    token: str = Field(min_length=1, max_length=8192, repr=False)


class Unsubscribe(Params):
    subscription: str = Field(min_length=1, max_length=64)


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        self.code, self.message = code, message


# handler(connection, validated params) -> JSON result
type Handler = Callable[["Connection", Any], Awaitable[Any]]


@dataclass(frozen=True)
class Method:
    params: type[BaseModel]
    handler: Handler
    permission: str | None = None


methods: dict[str, Method] = {}


def register(
    name: str,
    params: type[BaseModel],
    handler: Handler,
    *,
    permission: str | None = None,
) -> None:
    if name in methods or name in {
        "auth.login",
        "system.ping",
        "subscriptions.unsubscribe",
    }:
        raise ValueError("Duplicate RPC method")
    methods[name] = Method(params, handler, permission)


def error(identity: object, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": identity,
        "error": {"code": code, "message": message},
    }


class Connection:
    def __init__(self, socket: WebSocket) -> None:
        self.socket = socket
        self.factory: SessionFactory = socket.app.state.module_session_factory
        self.request = Request({**socket.scope, "type": "http", "method": "GET"})
        self.token: str | None = None
        self.lock = asyncio.Lock()
        self.subscriptions: dict[str, asyncio.Task[None]] = {}
        self.starts: list[asyncio.Event] = []

    async def authorize(
        self, session: AsyncSession, permission: str | None = None
    ) -> User:
        if not self.token:
            raise RpcError(-32001, "Authentication required")
        try:
            user = await get_current_user(session, self.request, self.token, None)
        except HTTPException:
            raise RpcError(-32001, "Authentication expired or invalid") from None
        if permission and not user.is_superuser:
            keys = await get_user_permission_keys(session=session, user_id=user.id)
            if permission not in keys:
                raise RpcError(-32003, "Permission denied")
        return user

    async def send(self, value: dict[str, Any] | list[dict[str, Any]]) -> None:
        async with self.lock:
            await asyncio.wait_for(self.socket.send_json(value), timeout=10)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def subscribe(self, run: Callable[[str], Awaitable[None]]) -> str:
        if len(self.subscriptions) >= 16:
            raise RpcError(-32000, "Subscription limit reached")
        identity = str(uuid.uuid4())
        ready = asyncio.Event()
        self.starts.append(ready)

        async def watch() -> None:
            try:
                await ready.wait()
                await run(identity)
            except RpcError as exc:
                with suppress(RuntimeError, WebSocketDisconnect, TimeoutError):
                    await self.notify(
                        "subscriptions.error",
                        {
                            "subscription": identity,
                            "error": {"code": exc.code, "message": exc.message},
                        },
                    )
                    if exc.code == -32001:
                        await self.socket.close(code=1008)
            except RedisError, OSError, TimeoutError:
                with suppress(RuntimeError, WebSocketDisconnect):
                    await self.socket.close(code=1013)
            except WebSocketDisconnect:
                pass
            except Exception as exc:
                logger.error("RPC subscription failed (%s)", type(exc).__name__)
                with suppress(RuntimeError, WebSocketDisconnect, TimeoutError):
                    await self.socket.close(code=1011)
            finally:
                self.subscriptions.pop(identity, None)

        self.subscriptions[identity] = asyncio.create_task(watch())
        return identity

    async def dispatch(self, value: object) -> dict[str, Any] | None:
        if (
            not isinstance(value, dict)
            or value.get("jsonrpc") != "2.0"
            or not isinstance(value.get("method"), str)
        ):
            return error(None, -32600, "Invalid Request")
        identity = value.get("id")
        if identity is not None and type(identity) not in (str, int, float):
            return error(None, -32600, "Invalid Request")
        notification = "id" not in value
        try:
            params = value.get("params", {})
            # Methods use named params; [] is equivalent to no arguments.
            if params == []:
                params = {}
            if not isinstance(params, dict):
                raise RpcError(-32602, "Invalid params")
            name = value["method"]
            if name == "auth.login":
                login = Login.model_validate(params)
                if self.token is not None:
                    raise RpcError(-32000, "Already authenticated")
                self.token = login.token
                try:
                    async with self.factory() as session:
                        await self.authorize(session)
                except RpcError:
                    self.token = None
                    raise
                result = {"version": 1}
            else:
                definition = methods.get(name)
                async with self.factory() as session:
                    await self.authorize(
                        session, definition.permission if definition else None
                    )
                if name == "system.ping":
                    Params.model_validate(params)
                    result = {"pong": True}
                elif name == "subscriptions.unsubscribe":
                    unsubscribe = Unsubscribe.model_validate(params)
                    task = self.subscriptions.pop(unsubscribe.subscription, None)
                    if task:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    result = {"removed": task is not None}
                elif definition:
                    options = definition.params.model_validate(params)
                    async with asyncio.timeout(30):
                        result = await definition.handler(self, options)
                else:
                    raise RpcError(-32601, "Method not found")
            response = {"jsonrpc": "2.0", "id": identity, "result": result}
        except ValidationError:
            response = error(identity, -32602, "Invalid params")
        except RpcError as exc:
            response = error(identity, exc.code, exc.message)
        except RedisError, OSError, TimeoutError:
            response = error(identity, -32002, "Service unavailable")
        except Exception as exc:
            logger.error("RPC method failed (%s)", type(exc).__name__)
            response = error(identity, -32603, "Internal error")
        return None if notification else response

    async def run(self) -> None:
        started, count = time.monotonic(), 0
        auth_deadline = started + 5
        try:
            while True:
                frame = await asyncio.wait_for(
                    self.socket.receive(),
                    timeout=30
                    if self.token
                    else max(0.01, auth_deadline - time.monotonic()),
                )
                if frame["type"] == "websocket.disconnect":
                    return
                raw = frame.get("text")
                if not isinstance(raw, str) or len(raw.encode()) > 16384:
                    await self.socket.close(code=1009)
                    return
                try:

                    def invalid_constant(_: str) -> NoReturn:
                        raise ValueError()

                    def finite_float(value: str) -> float:
                        parsed = float(value)
                        if not math.isfinite(parsed):
                            raise ValueError()
                        return parsed

                    value = json.loads(
                        raw, parse_constant=invalid_constant, parse_float=finite_float
                    )
                except ValueError, RecursionError:
                    await self.send(error(None, -32700, "Parse error"))
                    continue
                batch = isinstance(value, list)
                items = value if batch else [value]
                if not items or len(items) > 20:
                    await self.send(error(None, -32600, "Invalid Request"))
                    continue
                if time.monotonic() - started >= 10:
                    started, count = time.monotonic(), 0
                count += len(items)
                if count > 100:
                    await self.socket.close(code=1008)
                    return
                responses: list[dict[str, Any]] = []
                for item in items:
                    response = await self.dispatch(item)
                    if response is not None:
                        responses.append(response)
                if responses:
                    await self.send(responses if batch else responses[0])
                for ready in self.starts:
                    ready.set()
                self.starts.clear()
        finally:
            tasks = list(self.subscriptions.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


@router.websocket("/rpc/ws")
async def websocket(socket: WebSocket) -> Any:
    origin = socket.headers.get("origin")
    same_origin = (
        str(socket.base_url)
        .replace("ws://", "http://", 1)
        .replace("wss://", "https://", 1)
        .rstrip("/")
    )
    allowed_origins = get_app_settings().all_cors_origins
    if (
        origin
        and "*" not in allowed_origins
        and origin.rstrip("/") not in {same_origin, *allowed_origins}
    ):
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        await Connection(socket).run()
    except TimeoutError, WebSocketDisconnect:
        with suppress(RuntimeError, WebSocketDisconnect):
            await socket.close(code=1008)

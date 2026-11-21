"""Per-printer Moonraker JSON-RPC socket, subscriptions and filtered wire logging."""

import asyncio
import json
import logging
import math
import re
import time
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, WebsocketUrl, field_validator
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from agent.modules.base import Emitter
from agent.modules.retry import Retry
from agent.schemas import StrictModel

DEFAULT_EVENTS = [
    "notify_status_update",
    "notify_klippy_ready",
    "notify_klippy_shutdown",
    "notify_klippy_disconnected",
]
DEFAULT_OBJECTS = {
    "print_stats": None,
    "exclude_object": ["current_object"],
    "toolhead": ["extruder"],
    "virtual_sdcard": None,
    "extruder": None,
    "heater_bed": None,
    "webhooks": None,
}


def is_temperature_object(name: str) -> bool:
    return len(name) <= 128 and (
        name == "heater_bed"
        or re.fullmatch(r"extruder[0-9]*", name) is not None
        or name.startswith(
            ("temperature_sensor ", "temperature_fan ", "heater_generic ")
        )
    )


class WireLogging(StrictModel):
    send: bool = False
    receive: bool = False
    events: list[str] = Field(default_factory=lambda: ["*"], max_length=100)
    payload: bool = False
    level: Literal["DEBUG", "INFO", "WARNING"] = "INFO"

    @field_validator("events")
    @classmethod
    def valid_events(cls, values: list[str]) -> list[str]:
        if any(
            value != "*" and not re.fullmatch(r"[a-z][a-z0-9_.-]{0,127}", value)
            for value in values
        ):
            raise ValueError("Use exact event/method names or *")
        return list(dict.fromkeys(values))


class WebSocketConfig(StrictModel):
    enabled: bool = True
    url: WebsocketUrl | None = None
    objects: dict[str, list[str] | None] | None = Field(default=None, max_length=100)
    capture_events: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EVENTS), max_length=100
    )
    logging: WireLogging = Field(default_factory=WireLogging)
    request_timeout: float = Field(default=30, ge=1, le=120)
    ping_interval: float = Field(default=30, ge=5, le=120)
    status_interval: float = Field(default=2, ge=0.5, le=60)

    @field_validator("capture_events")
    @classmethod
    def valid_events(cls, values: list[str]) -> list[str]:
        return WireLogging.valid_events(values)

    @field_validator("objects")
    @classmethod
    def valid_objects(cls, value):
        if value is not None:
            for name, fields in value.items():
                if (
                    not name.strip()
                    or len(name) > 128
                    or (
                        fields is not None
                        and (
                            len(fields) > 100
                            or any(
                                not field.strip() or len(field) > 128
                                for field in fields
                            )
                        )
                    )
                ):
                    raise ValueError("Invalid object subscription")
        return value

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        if value and (
            value.username or value.password or value.query or value.fragment
        ):
            raise ValueError(
                "WebSocket URL must not contain credentials, query or fragment"
            )
        return value


class DirectConnect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        return exc


class RpcError(RuntimeError):
    """A remote RPC failed; remote text is deliberately excluded from logs."""

    def __init__(self, message: str, *, code: int | None = None):
        super().__init__(message)
        self.code = code


def websocket_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    return urlunsplit(
        (
            "wss" if parts.scheme == "https" else "ws",
            parts.netloc,
            parts.path.rstrip("/") + "/websocket",
            "",
            "",
        )
    )


def _matches(filters: list[str], method: str) -> bool:
    return "*" in filters or method in filters


def _reject_constant(_value: str):
    raise ValueError("Invalid JSON numeric constant")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Non-finite JSON number")
    return result


class MoonrakerSocket:
    def __init__(
        self,
        config: WebSocketConfig,
        *,
        base_url: str,
        api_key: str,
        printer_id: str,
        printer_version: int,
        variant: str | None,
        logger,
    ):
        self.config = config
        self.url = str(config.url) if config.url else websocket_url(base_url)
        self.api_key = api_key
        self.printer_id, self.printer_version = printer_id, printer_version
        self.objects = dict(
            config.objects if config.objects is not None else DEFAULT_OBJECTS
        )
        if config.objects is None and variant in {"creality", "creality_nexusp"}:
            self.objects["box"] = None
        self.logger = (
            logging.LoggerAdapter(logger.logger, logger.extra, merge_extra=True)
            if isinstance(logger, logging.LoggerAdapter)
            else logger
        )
        self.socket = None
        self.pending: dict[int, tuple[str, asyncio.Future]] = {}
        self.sequence = 0
        self.snapshot: dict[str, Any] = {}
        self.eventtime: float | None = None
        self.estimated_duration: float | None = None
        self.dirty = False
        self.last_status = 0.0

    @property
    def connected(self) -> bool:
        return self.socket is not None

    def _envelope(self) -> dict[str, Any]:
        return {
            "printer_id": self.printer_id,
            "printer_version": self.printer_version,
            "observed_at": datetime.now(UTC).isoformat(),
        }

    def _redact(self, value, depth=0):
        if depth > 6:
            return "[truncated]"
        if isinstance(value, dict):
            return {
                key: "[redacted]"
                if re.search(
                    r"api.?key|token|password|secret|auth|credential|access.?code",
                    key,
                    re.I,
                )
                else self._redact(item, depth + 1)
                for key, item in list(value.items())[:100]
            }
        if isinstance(value, list):
            return [self._redact(item, depth + 1) for item in value[:100]]
        if isinstance(value, str):
            return value.replace(self.api_key, "[redacted]") if self.api_key else value
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value

    def _log(self, direction: str, method: str, data: dict[str, Any]) -> None:
        settings = self.config.logging
        if not getattr(settings, direction) or not _matches(settings.events, method):
            return
        # Wildcard logging must not flood logs with continuous temperature updates.
        # Explicit selection still allows full status diagnostics.
        if method == "notify_status_update" and method not in settings.events:
            return
        extra = {
            "printer_id": self.printer_id,
            "direction": direction,
            "event": method.replace(self.api_key, "[redacted]")
            if self.api_key
            else method,
        }
        if settings.payload:
            payload = self._redact(data)
            size = len(
                json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            )
            extra["ws_payload"] = (
                payload if size <= 4096 else {"truncated": True, "size_bytes": size}
            )
        self.logger.log(
            getattr(logging, settings.level), "Moonraker WebSocket message", extra=extra
        )

    async def request(self, method: str, params: dict[str, Any] | None = None):
        if self.socket is None:
            raise ConnectionError("Moonraker socket is disconnected")
        self.sequence += 1
        request_id = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = (method, future)
        data = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": request_id,
        }
        try:
            async with asyncio.timeout(self.config.request_timeout):
                await self.socket.send(json.dumps(data, allow_nan=False))
                self._log("send", method, data)
                return await future
        except WebSocketException:
            raise ConnectionError("Moonraker socket closed") from None
        finally:
            self.pending.pop(request_id, None)
            if not future.done():
                future.cancel()

    async def _receive(self, socket, queue: asyncio.Queue) -> None:
        try:
            async for raw in socket:
                if not isinstance(raw, str):
                    continue
                try:
                    data = json.loads(
                        raw, parse_constant=_reject_constant, parse_float=_finite_float
                    )
                except ValueError, RecursionError:
                    self.logger.warning(
                        "Ignoring malformed Moonraker WebSocket message"
                    )
                    continue
                if not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
                    continue
                request_id = data.get("id")
                if type(request_id) is int:
                    pending = self.pending.get(request_id)
                    if pending:
                        method, future = pending
                        self._log("receive", method, data)
                        if not future.done():
                            if "error" in data:
                                error = data["error"]
                                code = (
                                    error.get("code")
                                    if isinstance(error, dict)
                                    else None
                                )
                                future.set_exception(
                                    RpcError(
                                        "Moonraker RPC failed",
                                        code=code if type(code) is int else None,
                                    )
                                )
                            elif "result" in data:
                                future.set_result(data["result"])
                            else:
                                future.set_exception(
                                    RpcError("Invalid Moonraker RPC response")
                                )
                    continue
                method = data.get("method")
                if not isinstance(method, str) or not re.fullmatch(
                    r"[a-z][a-z0-9_.-]{0,127}", method
                ):
                    continue
                self._log("receive", method, data)
                if method in {
                    "notify_klippy_ready",
                    "notify_klippy_shutdown",
                    "notify_klippy_disconnected",
                } or _matches(self.config.capture_events, method):
                    try:
                        queue.put_nowait(data)
                    except asyncio.QueueFull:
                        raise ConnectionError(
                            "Moonraker event queue overflow"
                        ) from None
            raise ConnectionError("Moonraker socket closed")
        finally:
            for _, future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("Moonraker socket closed"))

    async def _subscribe(self, emit: Emitter) -> None:
        try:
            available = await self.request("printer.objects.list")
        except RpcError as exc:
            if exc.code != -32601:
                raise
            # Some compatible servers expose subscriptions without object discovery.
            objects = dict(self.objects)
        else:
            if not isinstance(available, dict) or not isinstance(
                available.get("objects"), list
            ):
                raise RpcError("Invalid object list")
            if self.config.objects is None:
                self.objects = {
                    name: fields
                    for name, fields in self.objects.items()
                    if not is_temperature_object(name) or name in DEFAULT_OBJECTS
                }
                for name in available["objects"]:
                    if isinstance(name, str) and is_temperature_object(name):
                        self.objects.setdefault(name, ["temperature", "target"])
            objects = {
                name: fields
                for name, fields in self.objects.items()
                if name in available["objects"]
            }
        initial = await self.request("printer.objects.subscribe", {"objects": objects})
        if not isinstance(initial, dict) or not isinstance(initial.get("status"), dict):
            raise RpcError("Invalid subscription result")
        self.snapshot = {}
        self.estimated_duration = None
        self.eventtime = None
        self.last_status = 0
        await self._handle(
            {
                "method": "notify_status_update",
                "params": [initial["status"], initial.get("eventtime")],
            },
            emit,
        )

    def _material_selection(self):
        box = self.snapshot.get("box", {})
        return (
            *(box.get(key) for key in ("state", "enable", "filament", "last_tnn")),
            *(
                (unit.get("state"), unit.get("filament"))
                if isinstance(unit, dict)
                else None
                for unit in (box.get(f"T{index}") for index in range(1, 5))
            ),
        )

    async def _flush(self, emit: Emitter, *, force: bool = False) -> None:
        if self.dirty and (
            force or time.monotonic() - self.last_status >= self.config.status_interval
        ):
            await emit(
                "event",
                "moonraker.status",
                {
                    **self._envelope(),
                    "status": json.loads(json.dumps(self.snapshot)),
                    "eventtime": self.eventtime,
                    "estimated_duration": self.estimated_duration,
                },
            )
            self.last_status = time.monotonic()
            self.dirty = False

    async def _handle(self, data: dict[str, Any], emit: Emitter) -> None:
        method = data["method"]
        if method in {"notify_klippy_shutdown", "notify_klippy_disconnected"}:
            await self._flush(emit, force=True)
            self.snapshot = {}
            self.dirty = False
            await emit(
                "event",
                "moonraker.connection",
                {**self._envelope(), "state": method.removeprefix("notify_")},
            )
        if not _matches(self.config.capture_events, method):
            return
        params = data.get("params", [])
        if not isinstance(params, list):
            return
        if method == "notify_status_update":
            if not params or not isinstance(params[0], dict):
                return
            eventtime = (
                params[1]
                if len(params) > 1 and type(params[1]) in (int, float)
                else None
            )
            if (
                eventtime is not None
                and self.eventtime is not None
                and eventtime < self.eventtime
            ):
                return
            if eventtime is not None:
                self.eventtime = eventtime
            previous_stats = self.snapshot.get("print_stats", {}).copy()
            previous_webhooks = self.snapshot.get("webhooks", {}).copy()
            previous_tool = self.snapshot.get("toolhead", {}).get("extruder")
            previous_material = self._material_selection()

            def merge(target, changes):
                for key, value in changes.items():
                    if isinstance(value, dict) and isinstance(target.get(key), dict):
                        merge(target[key], value)
                    else:
                        target[key] = value

            for name, fields in params[0].items():
                if name in self.objects and isinstance(fields, dict):
                    allowed = self.objects[name]
                    merge(
                        self.snapshot.setdefault(name, {}),
                        {
                            key: value
                            for key, value in fields.items()
                            if allowed is None or key in allowed
                        },
                    )
            stats = self.snapshot.get("print_stats", {})
            filename = stats.get("filename")
            new_print = stats.get("state") == "printing" and previous_stats.get(
                "state"
            ) not in {"printing", "paused"}
            if filename != previous_stats.get("filename") or new_print:
                self.estimated_duration = None
                if isinstance(filename, str) and filename:
                    try:
                        metadata = await self.request(
                            "server.files.metadata", {"filename": filename}
                        )
                    except RpcError, TimeoutError:
                        metadata = {}
                    estimate = (
                        metadata.get("estimated_time")
                        if isinstance(metadata, dict)
                        else None
                    )
                    if type(estimate) in (int, float) and 0 <= estimate <= 1e308:
                        self.estimated_duration = float(estimate)
            self.dirty = True
            await self._flush(
                emit,
                force=(
                    previous_stats.get("state") != stats.get("state")
                    or previous_stats.get("message") != stats.get("message")
                    or previous_webhooks != self.snapshot.get("webhooks", {})
                    or previous_tool
                    != self.snapshot.get("toolhead", {}).get("extruder")
                    or previous_material != self._material_selection()
                ),
            )
        else:
            await emit(
                "event",
                "moonraker.notification",
                {**self._envelope(), "method": method, "params": params},
            )

    async def _consume(self, queue: asyncio.Queue, emit: Emitter) -> None:
        await self._subscribe(emit)
        await emit(
            "event", "moonraker.connection", {**self._envelope(), "state": "online"}
        )
        while True:
            try:
                data = await asyncio.wait_for(
                    queue.get(), timeout=self.config.status_interval
                )
            except TimeoutError:
                await self._flush(emit)
                continue
            if data["method"] == "notify_klippy_ready":
                await self._subscribe(emit)
                await emit(
                    "event",
                    "moonraker.connection",
                    {**self._envelope(), "state": "online"},
                )
            await self._handle(data, emit)
            await self._flush(emit)

    async def run(self, emit: Emitter) -> None:
        retry = Retry(self.logger, "Moonraker")
        while True:
            delay = 0.0
            try:
                headers = {"X-Api-Key": self.api_key} if self.api_key else {}
                async with DirectConnect(
                    self.url,
                    additional_headers=headers,
                    proxy=None,
                    open_timeout=10,
                    close_timeout=5,
                    ping_interval=self.config.ping_interval,
                    ping_timeout=self.config.ping_interval,
                    max_size=1048576,
                    max_queue=16,
                ) as socket:
                    retry.succeeded()
                    self.socket = socket
                    queue: asyncio.Queue = asyncio.Queue(maxsize=128)
                    tasks = [
                        asyncio.create_task(self._receive(socket, queue)),
                        asyncio.create_task(self._consume(queue, emit)),
                    ]
                    try:
                        done, _ = await asyncio.wait(
                            tasks, return_when=asyncio.FIRST_COMPLETED
                        )
                        for task in done:
                            task.result()
                    finally:
                        self.socket = None
                        for task in tasks:
                            task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
            except (WebSocketException, OSError, TimeoutError, RpcError) as exc:
                # Warned once per outage (printer off: quiet, slower retries).
                delay = retry.failed(type(exc).__name__)
            finally:
                self.socket = None
                self.snapshot = {}
                self.dirty = False
                for _, future in self.pending.values():
                    if not future.done():
                        future.set_exception(ConnectionError("Moonraker socket closed"))
                # The agent emitter is nonblocking; report stale state even on shutdown.
                with suppress(Exception):
                    await emit(
                        "event",
                        "moonraker.connection",
                        {**self._envelope(), "state": "offline"},
                    )
            await asyncio.sleep(delay or retry.first)

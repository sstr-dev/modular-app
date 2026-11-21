"""Shared base for printers polled over a REST API (OctoPrint, PrusaLink).

Subclasses translate provider responses into the provider-independent printer
wire contract (agent/printers.py) and implement control and file upload. Topics
are `<plugin>.info` (identity), `<plugin>.status` (state) and
`<plugin>.connection`, as the backend expects for every provider.
"""

import asyncio
import math
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx2 as httpx
from pydantic import Field, HttpUrl, SecretStr, field_validator

from agent.modules.base import Emitter, ModuleContext, Payload
from agent.modules.retry import Retry
from agent.printers import (
    PrinterConnection,
    PrinterIdentity,
    PrinterSpeedRequest,
    PrinterState,
    PrinterTemperatureRequest,
)
from agent.schemas import StrictModel

CONTROL = ("pause", "resume", "cancel")
MOTION = ("home", "temperature", "speed")
FILE_DOWNLOAD_SECONDS = 1800
FILE_UPLOAD_SECONDS = 1800


class HttpParameters(StrictModel):
    url: HttpUrl
    api_key: SecretStr | None = None

    @field_validator("url")
    @classmethod
    def connection_url(cls, value: HttpUrl) -> HttpUrl:
        if value.username or value.password or value.query or value.fragment:
            raise ValueError("Use a base URL without credentials, query or fragment")
        return value

    @field_validator("api_key")
    @classmethod
    def header_value(cls, value: SecretStr | None) -> SecretStr | None:
        if value and any(char in value.get_secret_value() for char in "\r\n"):
            raise ValueError("Invalid API key")
        return value


class PrintFileRequest(StrictModel):
    url: str = Field(max_length=4096)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str = Field(
        min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+\.b?gcode$"
    )
    start: bool = True


def number(value: Any) -> float | None:
    if type(value) not in (int, float):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def positive(value: Any) -> float | None:
    value = number(value)
    return value if value is not None and value >= 0 else None


class HttpPrinterModule:
    plugin = "printer"
    # Motion topics this provider implements (home, temperature, speed).
    motion_actions: frozenset[str] = frozenset()
    parameters_model = HttpParameters
    # Print file types the printer accepts.
    file_extensions: tuple[str, ...] = (".gcode",)

    def __init__(self, context: ModuleContext, options: dict[str, Any]):
        self.context = context
        self.printer_id = str(options["printer_id"])
        self.printer_version = int(options["printer_version"])
        self.parameters = self.parameters_model.model_validate(
            options["provider_parms"]
        )
        self.status_interval = float(options.get("status_interval", 5))
        self.report_interval = float(options.get("report_interval", 60))
        self.online: bool | None = None

    # HTTP -----------------------------------------------------------------

    def headers(self) -> dict[str, str]:
        key = self.parameters.api_key
        return {"X-Api-Key": key.get_secret_value()} if key else {}

    def auth(self) -> httpx.Auth | None:
        return None

    def url(self, path: str) -> str:
        return str(self.parameters.url).rstrip("/") + path

    async def request(self, method: str, path: str, *, timeout: float = 10, **kwargs):
        headers = {**self.headers(), **kwargs.pop("headers", {})}
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False, auth=self.auth()
        ) as client:
            return await client.request(
                method, self.url(path), headers=headers, **kwargs
            )

    async def stream(self, path: str, *, timeout: float = 60) -> AsyncIterator[bytes]:
        """Response body in chunks; closing the iterator ends the download."""
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False, auth=self.auth()
        ) as client:
            async with client.stream(
                "GET", self.url(path), headers=self.headers()
            ) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes():
                    yield chunk

    async def get_json(self, path: str, *, allow: tuple[int, ...] = ()) -> Any:
        response = await self.request("GET", path)
        if response.status_code in allow:
            return None
        response.raise_for_status()
        return response.json() if response.content else None

    # Contract ---------------------------------------------------------------

    def envelope(self) -> dict[str, Any]:
        return {
            "printer_id": self.printer_id,
            "printer_version": self.printer_version,
            "observed_at": datetime.now(UTC).isoformat(),
        }

    def state(self, **values) -> Payload:
        return PrinterState(**self.envelope(), **values).model_dump(mode="json")

    def identity(self, **values) -> Payload:
        values = {key: value for key, value in values.items() if value is not None}
        return PrinterIdentity(**self.envelope(), **values).model_dump(
            mode="json", exclude_none=True
        )

    async def read_state(self) -> Payload:
        raise NotImplementedError

    async def read_identity(self) -> Payload:
        raise NotImplementedError

    async def control(self, action: str) -> None:
        raise NotImplementedError

    async def home(self) -> None:
        raise NotImplementedError

    async def set_temperature(self, request: PrinterTemperatureRequest) -> None:
        raise NotImplementedError

    async def set_speed(self, percent: int) -> None:
        raise NotImplementedError

    async def upload(
        self, filename: str, content: bytes, start: bool
    ) -> dict[str, Any]:
        raise NotImplementedError

    # Loop -----------------------------------------------------------------

    async def _connection(self, emit: Emitter, online: bool) -> None:
        if self.online == online:
            return
        self.online = online
        await emit(
            "event",
            f"{self.plugin}.connection",
            PrinterConnection(
                **self.envelope(), connection="online" if online else "offline"
            ).model_dump(mode="json"),
        )

    async def run(self, emit: Emitter) -> None:
        last_identity = 0.0
        loop = asyncio.get_running_loop()
        retry = Retry(self.context.logger, self.plugin, first=self.status_interval)
        while True:
            wait = self.status_interval
            try:
                state = await self.read_state()
                retry.succeeded()
                await self._connection(emit, True)
                await emit("event", f"{self.plugin}.status", state)
                if loop.time() - last_identity >= self.report_interval:
                    await emit(
                        "event", f"{self.plugin}.info", await self.read_identity()
                    )
                    last_identity = loop.time()
            except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
                # Warned once per outage; slower polls while the printer is off.
                wait = max(wait, retry.failed(type(exc).__name__))
                await self._connection(emit, False)
            await asyncio.sleep(wait)

    # Commands ---------------------------------------------------------------

    async def print_file(self, request: PrintFileRequest) -> Payload:
        transfers = self.context.transfers
        if transfers is None:
            raise ValueError("File transfers are unavailable")
        if not request.filename.lower().endswith(self.file_extensions):
            raise ValueError(f"{self.plugin} does not accept this file type")
        transfer = transfers.start_download(
            request.url, sha256=request.sha256, timeout_seconds=FILE_DOWNLOAD_SECONDS
        )
        try:
            path = await transfers.wait(transfer)
            content = await asyncio.to_thread(path.read_bytes)
            result = await self.upload(request.filename, content, request.start)
        finally:
            await transfers.remove(transfer)
        return {"printer_id": self.printer_id, **result}

    async def execute(self, topic: str, payload: Payload) -> Payload:
        action = topic.removeprefix(f"{self.plugin}.")
        if action == "print_file":
            return await self.print_file(PrintFileRequest.model_validate(payload))
        if action in CONTROL:
            if payload:
                raise ValueError("Printer control takes no parameters")
            await self.control(action)
            return {"printer_id": self.printer_id, "action": action, "accepted": True}
        if action in MOTION and f"{self.plugin}.{action}" in self.motion_actions:
            if action == "home":
                if payload:
                    raise ValueError("Homing takes no parameters")
                await self.home()
            elif action == "temperature":
                await self.set_temperature(
                    PrinterTemperatureRequest.model_validate(payload)
                )
            else:
                await self.set_speed(
                    PrinterSpeedRequest.model_validate(payload).percent
                )
            return {"printer_id": self.printer_id, "action": action, "accepted": True}
        if action == "info" and not payload:
            return await self.read_identity()
        raise ValueError(f"Unsupported {self.plugin} command or parameters")


class HttpPrinterConfig(StrictModel):
    printer_id: uuid.UUID
    printer_version: int = Field(ge=1)
    provider_variant: str | None = None
    status_interval: float = Field(default=5, ge=1, le=300)
    report_interval: int = Field(default=60, ge=5, le=3600)


def actions(plugin: str, *, motion: bool = False) -> frozenset[str]:
    names = ("info", "print_file", *CONTROL, *(MOTION if motion else ()))
    return frozenset(f"{plugin}.{name}" for name in names)

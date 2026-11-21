"""Moonraker reporting and opt-in print control, isolated per printer instance."""

import asyncio
import math
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import httpx2 as httpx
from pydantic import BaseModel, Field, HttpUrl, SecretStr, field_validator

from agent.modules.base import Emitter, ModuleContext, Payload
from agent.modules.moonraker_socket import (
    MoonrakerSocket,
    RpcError,
    WebSocketConfig,
    is_temperature_object,
)
from agent.modules.retry import Retry
from agent.printers import (
    PrinterConnection,
    PrinterHistory,
    PrinterHistoryRequest,
    PrinterIdentity,
    PrinterJob,
    PrinterSpeedRequest,
    PrinterState,
    PrinterTemperatureRequest,
)
from agent.schemas import StrictModel

CONTROL_METHODS = {
    "pause": "printer.print.pause",
    "resume": "printer.print.resume",
    "cancel": "printer.print.cancel",
}
CONTROL_ACTIONS = frozenset(f"moonraker.{action}" for action in CONTROL_METHODS)
FILE_ACTIONS = frozenset({"moonraker.print_file"})
MOTION_ACTIONS = frozenset(
    {"moonraker.home", "moonraker.temperature", "moonraker.speed"}
)
FILE_DOWNLOAD_SECONDS = 1800
FILE_UPLOAD_SECONDS = 1800


class MoonrakerParameters(StrictModel):
    url: HttpUrl
    api_key: SecretStr | None = None
    websocket: WebSocketConfig = Field(default_factory=WebSocketConfig)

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
        min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f]+\.gcode$"
    )
    start: bool = True


class MoonrakerConfig(StrictModel):
    printer_id: uuid.UUID
    printer_version: int = Field(ge=1)
    provider_variant: Literal["default", "creality", "creality_nexusp"] | None = (
        "default"
    )
    provider_parms: MoonrakerParameters
    report_interval: int = Field(default=60, ge=5, le=3600)


class PrinterInfo(BaseModel):
    hostname: str = Field(max_length=256, strict=True)
    software_version: str = Field(max_length=256, strict=True)


class MoonrakerModule:
    def __init__(self, context: ModuleContext, options: dict[str, Any]):
        self.context = context
        self.config = MoonrakerConfig.model_validate(options)
        parameters = self.config.provider_parms
        self.websocket = MoonrakerSocket(
            parameters.websocket,
            base_url=str(parameters.url),
            api_key=parameters.api_key.get_secret_value() if parameters.api_key else "",
            printer_id=str(self.config.printer_id),
            printer_version=self.config.printer_version,
            variant=self.config.provider_variant,
            logger=context.logger,
        )

    def _headers(self) -> dict[str, str]:
        key = self.config.provider_parms.api_key
        return {"X-Api-Key": key.get_secret_value()} if key else {}

    def _url(self, path: str) -> str:
        return str(self.config.provider_parms.url).rstrip("/") + path

    async def _rest(
        self,
        http_method: str,
        path: str,
        params: dict[str, Any] | None = None,
        **kwargs,
    ):
        """Moonraker HTTP API; used when the WebSocket is not connected."""
        timeout = kwargs.pop("timeout", 10)
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False
        ) as client:
            response = await client.request(
                http_method,
                self._url(path),
                params=params,
                headers=self._headers(),
                **kwargs,
            )
            response.raise_for_status()
            return response.json()["result"]

    async def _call(
        self, method: str, params: dict[str, Any] | None = None, *, post: bool
    ):
        """JSON-RPC over the WebSocket, else the equivalent REST endpoint.

        Moonraker mirrors methods as paths: printer.print.pause -> /printer/print/pause.
        """
        if self.websocket.connected:
            if params is None:
                return await self.websocket.request(method)
            return await self.websocket.request(method, params)
        return await self._rest(
            "POST" if post else "GET", "/" + method.replace(".", "/"), params
        )

    async def info(self) -> Payload:
        source_body = await self._call("printer.info", post=False)
        info = PrinterInfo.model_validate(source_body)
        return PrinterIdentity(
            printer_id=str(self.config.printer_id),
            printer_version=self.config.printer_version,
            observed_at=datetime.now(UTC).isoformat(),
            name=info.hostname,
            firmware_version=info.software_version,
            source_body=self.websocket._redact(source_body),
        ).model_dump(mode="json", exclude_none=True)

    async def publish(
        self, emit: Emitter, kind: str, topic: str, payload: Payload
    ) -> None:
        envelope = {
            name: payload[name]
            for name in ("printer_id", "printer_version", "observed_at")
        }
        if topic == "moonraker.connection":
            payload = PrinterConnection(
                **envelope,
                connection="online" if payload.get("state") == "online" else "offline",
            ).model_dump(mode="json")
        elif topic == "moonraker.status":
            status = payload.get("status", {})

            def obj(name):
                value = status.get(name) if isinstance(status, dict) else None
                return value if isinstance(value, dict) else {}

            def number(value):
                try:
                    return (
                        float(value)
                        if type(value) in (int, float) and math.isfinite(value)
                        else None
                    )
                except OverflowError:
                    return None

            stats, sd = obj("print_stats"), obj("virtual_sdcard")
            info = stats.get("info")
            info = info if isinstance(info, dict) else {}
            current_layer = info.get("current_layer")
            total_layers = info.get("total_layer")
            current_object = obj("exclude_object").get("current_object")
            raw_state = stats.get("state")
            state = {
                "standby": "idle",
                "complete": "completed",
                "printing": "printing",
                "paused": "paused",
                "cancelled": "cancelled",
                "error": "error",
            }.get(raw_state if isinstance(raw_state, str) else "", "unknown")
            message = stats.get("message")
            if obj("webhooks").get("state") in ("shutdown", "error"):
                state = "error"
                message = obj("webhooks").get("state_message") or message
            message = (
                self.websocket._redact(message)[:4096]
                if isinstance(message, str) and message.strip()
                else None
            )
            progress, duration = (
                number(sd.get("progress")),
                number(stats.get("print_duration")),
            )
            estimated_duration = number(payload.get("estimated_duration"))
            filename = stats.get("filename")
            active_tool = obj("toolhead").get("extruder")
            if not isinstance(active_tool, str) or not 1 <= len(active_tool) <= 128:
                active_tool = None
            filament_used = number(stats.get("filament_used"))
            box = (
                obj("box")
                if self.config.provider_variant in {"creality", "creality_nexusp"}
                else {}
            )
            slots = []
            units = []
            active_slot = None
            last_slot = box.get("last_tnn")
            if not isinstance(last_slot, str) or not re.fullmatch(
                r"T[1-4][A-D]", last_slot
            ):
                last_slot = None
            for unit in range(1, 5):
                unit_id = f"T{unit}"
                data = box.get(unit_id)
                # Some firmware (K2 CFS) omits "state"; slot lists imply a unit.
                if not isinstance(data, dict) or (
                    data.get("state") != "connect"
                    and (
                        "state" in data or not isinstance(data.get("remain_len"), list)
                    )
                ):
                    continue
                humidity = number(data.get("dry_and_humidity"))
                units.append(
                    {
                        "id": unit_id,
                        "temperature": number(data.get("temperature")),
                        "humidity": humidity
                        if humidity is not None and 0 <= humidity <= 100
                        else None,
                    }
                )
                remaining = data.get("remain_len")
                for index, letter in enumerate("ABCD"):
                    slot = {"id": f"{unit_id}{letter}"}
                    percent = number(
                        remaining[index]
                        if isinstance(remaining, list) and index < len(remaining)
                        else None
                    )
                    if percent is not None and 0 <= percent <= 100:
                        slot["remaining_percent"] = percent
                    for sources, target, limit in (
                        (("material_id", "material_type"), "source_material_id", 128),
                        (("color_value",), "source_color", 128),
                        (("uuid",), "source_spool_id", 256),
                    ):
                        values = next(
                            (
                                data[source]
                                for source in sources
                                if isinstance(data.get(source), list)
                            ),
                            None,
                        )
                        value = (
                            values[index]
                            if isinstance(values, list) and index < len(values)
                            else None
                        )
                        if type(value) in (str, int):
                            value = str(value)
                            if (
                                value.lower() not in {"", "-1", "none", "unknown"}
                                and len(value) <= limit
                            ):
                                slot[target] = value
                    slots.append(slot)
                selected = data.get("filament")
                if (
                    box.get("state") == "connect"
                    and type(box.get("enable")) in (int, str)
                    and str(box["enable"]) == "1"
                    and type(box.get("filament")) in (int, str)
                    and str(box["filament"]) == str(unit)
                    and isinstance(selected, str)
                    and selected in ("A", "B", "C", "D")
                ):
                    active_slot = f"{unit_id}{selected}"
            payload = PrinterState(
                **envelope,
                state=state,
                message=message,
                current_layer=(
                    current_layer
                    if type(current_layer) is int and current_layer >= 0
                    else None
                ),
                total_layers=(
                    total_layers
                    if type(total_layers) is int and total_layers > 0
                    else None
                ),
                current_object=(
                    current_object[:1024]
                    if isinstance(current_object, str) and current_object
                    else None
                ),
                active_tool=active_tool,
                active_material_slot=active_slot,
                last_material_slot=last_slot,
                material_slots=slots,
                material_units=units,
                filament_used_mm=(
                    filament_used
                    if filament_used is not None and filament_used >= 0
                    else None
                ),
                filename=filename[:1024] if isinstance(filename, str) else None,
                progress=max(0, min(1, progress)) if progress is not None else None,
                print_duration=max(0, duration) if duration is not None else None,
                estimated_duration=(
                    estimated_duration
                    if estimated_duration is not None and estimated_duration >= 0
                    else None
                ),
                temperatures=[
                    {
                        "name": {"extruder": "nozzle", "heater_bed": "bed"}.get(
                            key, key
                        ),
                        "current": number(obj(key).get("temperature")),
                        "target": number(obj(key).get("target")),
                    }
                    for key in list(status)
                    if is_temperature_object(key) and obj(key)
                ][:100],
            ).model_dump(mode="json")
        await emit(kind, topic, payload)

    async def run(self, emit: Emitter) -> None:
        if not self.config.provider_parms.websocket.enabled:
            await self._report_identity(emit)
            return
        async with asyncio.TaskGroup() as tasks:

            async def normalized(kind, topic, payload):
                await self.publish(emit, kind, topic, payload)

            tasks.create_task(self.websocket.run(normalized))
            tasks.create_task(self._report_identity(emit))

    def _socket_failing(self) -> bool:
        return (
            self.config.provider_parms.websocket.enabled
            and not self.websocket.connected
        )

    async def _report_identity(self, emit: Emitter) -> None:
        retry = Retry(self.context.logger, "Moonraker identity query")
        while True:
            try:
                report = await self.info()
            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
                OSError,
                TimeoutError,
                RpcError,
            ) as exc:
                status = (
                    f" {exc.response.status_code}"
                    if isinstance(exc, httpx.HTTPStatusError)
                    else ""
                )
                # The WebSocket loop already reports an unreachable printer.
                quiet = self._socket_failing()
                await asyncio.sleep(
                    retry.failed(type(exc).__name__ + status, quiet=quiet)
                )
                continue
            retry.succeeded(quiet=self._socket_failing())
            await emit("event", "moonraker.info", report)
            await asyncio.sleep(self.config.report_interval)

    async def history(self, request: PrinterHistoryRequest) -> Payload:
        async with asyncio.timeout(5):
            source = await self._call(
                "server.history.list",
                {
                    "start": request.skip,
                    "limit": request.limit + 1,
                    "order": "desc",
                },
                post=False,
            )
        if not isinstance(source, dict) or not isinstance(source.get("jobs"), list):
            raise ValueError("Invalid history response")

        def number(value):
            if type(value) not in (int, float):
                return None
            try:
                value = float(value)
                return value if math.isfinite(value) and value >= 0 else None
            except OverflowError:
                return None

        def timestamp(value):
            value = number(value)
            try:
                return (
                    datetime.fromtimestamp(value, UTC).isoformat()
                    if value is not None
                    else None
                )
            except OverflowError, OSError, ValueError:
                return None

        states = {
            "in_progress": "printing",
            "completed": "completed",
            "cancelled": "cancelled",
            "error": "failed",
            "klippy_shutdown": "failed",
            "klippy_disconnect": "interrupted",
            "interrupted": "interrupted",
        }
        jobs = []
        for row in source["jobs"][: request.limit]:
            if not isinstance(row, dict):
                raise ValueError("Invalid history job")
            state = row.get("status")
            jobs.append(
                PrinterJob(
                    id=row.get("job_id"),
                    filename=row.get("filename"),
                    state=states.get(state, "unknown")
                    if isinstance(state, str)
                    else "unknown",
                    started_at=timestamp(row.get("start_time")),
                    finished_at=timestamp(row.get("end_time")),
                    print_duration=number(row.get("print_duration")),
                    total_duration=number(row.get("total_duration")),
                    filament_used_mm=number(row.get("filament_used")),
                )
            )
        return PrinterHistory(
            printer_id=str(self.config.printer_id),
            printer_version=self.config.printer_version,
            observed_at=datetime.now(UTC).isoformat(),
            skip=request.skip,
            limit=request.limit,
            has_more=len(source["jobs"]) > request.limit,
            data=jobs,
        ).model_dump(mode="json")

    async def control(self, action: str) -> Payload:
        await self._call(CONTROL_METHODS[action], post=True)
        return {
            "printer_id": str(self.config.printer_id),
            "action": action,
            "accepted": True,
        }

    async def gcode(self, action: str, script: str) -> Payload:
        await self._call("printer.gcode.script", {"script": script}, post=True)
        return {
            "printer_id": str(self.config.printer_id),
            "action": action,
            "accepted": True,
        }

    async def motion(self, action: str, payload: Payload) -> Payload:
        """Home all axes, set a heater target or the speed factor via G-code."""
        if action == "home":
            if payload:
                raise ValueError("Homing takes no parameters")
            return await self.gcode(action, "G28")
        if action == "temperature":
            request = PrinterTemperatureRequest.model_validate(payload)
            heater = (
                "heater_bed"
                if request.heater == "bed"
                else "extruder"
                if request.tool == 0
                else f"extruder{request.tool}"
            )
            return await self.gcode(
                action,
                f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={request.target:g}",
            )
        speed = PrinterSpeedRequest.model_validate(payload)
        return await self.gcode(action, f"M220 S{speed.percent}")

    async def print_file(self, request: PrintFileRequest) -> Payload:
        """Download a file from the backend, upload it to Moonraker, optionally print.

        Uploads always use HTTP: Moonraker accepts files only via its REST API.
        """
        transfers = self.context.transfers
        if transfers is None:
            raise ValueError("File transfers are unavailable")
        transfer = transfers.start_download(
            request.url, sha256=request.sha256, timeout_seconds=FILE_DOWNLOAD_SECONDS
        )
        try:
            path = await transfers.wait(transfer)

            def read():
                return path.read_bytes()

            content = await asyncio.to_thread(read)
            result = await self._rest(
                "POST",
                "/server/files/upload",
                files={"file": (request.filename, content, "application/octet-stream")},
                data={"root": "gcodes", "print": "true" if request.start else "false"},
                timeout=FILE_UPLOAD_SECONDS,
            )
        finally:
            await transfers.remove(transfer)
        item = result.get("item", {}) if isinstance(result, dict) else {}
        return {
            "printer_id": str(self.config.printer_id),
            "filename": str(item.get("path") or request.filename)[:1024],
            "started": bool(result.get("print_started"))
            if isinstance(result, dict)
            else False,
        }

    async def execute(self, topic: str, payload: Payload) -> Payload:
        if topic == "moonraker.print_file":
            return await self.print_file(PrintFileRequest.model_validate(payload))
        action = topic.removeprefix("moonraker.")
        if action in CONTROL_METHODS:
            if payload:
                raise ValueError("Printer control takes no parameters")
            return await self.control(action)
        if topic in MOTION_ACTIONS:
            return await self.motion(action, payload)
        if topic == "moonraker.history":
            return await self.history(PrinterHistoryRequest.model_validate(payload))
        if topic != "moonraker.info" or payload:
            raise ValueError("Unsupported Moonraker command or parameters")
        return await self.info()

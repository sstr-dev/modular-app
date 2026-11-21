"""OctoPrint REST driver (https://docs.octoprint.org/en/master/api/)."""

from typing import Any

from agent.modules.http_printer import (
    HttpParameters,
    HttpPrinterConfig,
    HttpPrinterModule,
    number,
    positive,
)
from agent.printers import PrinterTemperatureRequest


class OctoPrintConfig(HttpPrinterConfig):
    provider_parms: HttpParameters


class OctoPrintModule(HttpPrinterModule):
    plugin = "octoprint"
    motion_actions = frozenset(
        {"octoprint.home", "octoprint.temperature", "octoprint.speed"}
    )

    async def read_identity(self):
        version = await self.get_json("/api/version") or {}
        profiles = await self.get_json("/api/printerprofiles", allow=(403,)) or {}
        default = next(
            (
                profile
                for profile in (profiles.get("profiles") or {}).values()
                if isinstance(profile, dict) and profile.get("default")
            ),
            {},
        )
        model = default.get("model") or default.get("name")
        server = version.get("text") or (
            f"OctoPrint {version['server']}" if version.get("server") else None
        )
        return self.identity(
            name=str(default["name"])[:256] if default.get("name") else None,
            model=str(model)[:256] if model else None,
            firmware_version=str(server)[:256] if server else None,
        )

    async def read_state(self):
        # 409: no printer connected to OctoPrint (OctoPrint itself is reachable).
        printer = await self.get_json("/api/printer", allow=(409,))
        job = await self.get_json("/api/job") or {}
        if printer is None:
            return self.state(
                state="unknown", message="Printer not connected to OctoPrint"
            )
        flags = (printer.get("state") or {}).get("flags") or {}
        text = (printer.get("state") or {}).get("text")
        progress = job.get("progress") or {}
        completion = number(progress.get("completion"))
        details = job.get("job") or {}
        filename = ((details.get("file") or {}).get("name")) or None
        if (
            flags.get("error")
            or flags.get("closedOrError")
            and not flags.get("operational")
        ):
            state = "error"
        elif flags.get("paused") or flags.get("pausing"):
            state = "paused"
        elif flags.get("printing") or flags.get("cancelling"):
            state = "printing"
        elif flags.get("operational") and filename and completion is not None:
            # OctoPrint has no lasting "finished" state; the last job remains.
            state = "completed" if completion >= 100 else "cancelled"
        elif flags.get("operational"):
            state = "idle"
        else:
            state = "unknown"
        temperatures = []
        for name, values in (printer.get("temperature") or {}).items():
            if not isinstance(values, dict) or name == "history":
                continue
            temperatures.append(
                {
                    "name": {"tool0": "nozzle", "bed": "bed"}.get(name, name)[:128],
                    "current": number(values.get("actual")),
                    "target": number(values.get("target")),
                }
            )
        filament = (details.get("filament") or {}).get("tool0") or {}
        estimate = positive(details.get("estimatedPrintTime"))
        elapsed = positive(progress.get("printTime"))
        left = positive(progress.get("printTimeLeft"))
        if estimate is None and elapsed is not None and left is not None:
            estimate = elapsed + left
        return self.state(
            state=state,
            message=str(text)[:4096] if state == "error" and text else None,
            filename=filename[:1024] if filename else None,
            progress=max(0.0, min(1.0, completion / 100))
            if completion is not None
            else None,
            print_duration=elapsed,
            estimated_duration=estimate,
            filament_used_mm=positive(filament.get("length"))
            if state != "idle"
            else None,
            temperatures=temperatures[:100],
        )

    async def control(self, action: str) -> None:
        body = (
            {"command": "cancel"}
            if action == "cancel"
            else {"command": "pause", "action": action}
        )
        response = await self.request("POST", "/api/job", json=body)
        response.raise_for_status()

    async def _command(self, path: str, body: dict[str, Any]) -> None:
        response = await self.request("POST", path, json=body)
        response.raise_for_status()

    async def home(self) -> None:
        await self._command(
            "/api/printer/printhead", {"command": "home", "axes": ["x", "y", "z"]}
        )

    async def set_temperature(self, request: PrinterTemperatureRequest) -> None:
        if request.heater == "bed":
            await self._command(
                "/api/printer/bed", {"command": "target", "target": request.target}
            )
        else:
            await self._command(
                "/api/printer/tool",
                {
                    "command": "target",
                    "targets": {f"tool{request.tool}": request.target},
                },
            )

    async def set_speed(self, percent: int) -> None:
        if not 50 <= percent <= 200:
            raise ValueError("OctoPrint accepts a speed factor of 50-200 %")
        await self._command(
            "/api/printer/printhead", {"command": "feedrate", "factor": percent}
        )

    async def upload(
        self, filename: str, content: bytes, start: bool
    ) -> dict[str, Any]:
        response = await self.request(
            "POST",
            "/api/files/local",
            files={"file": (filename, content, "application/octet-stream")},
            data={"select": "true", "print": "true" if start else "false"},
            timeout=1800,
        )
        response.raise_for_status()
        result = response.json() if response.content else {}
        local = (result.get("files") or {}).get("local") or {}
        return {"filename": str(local.get("name") or filename)[:1024], "started": start}

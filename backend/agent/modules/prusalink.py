"""PrusaLink REST driver, API v1 (MK4/MK3.9/XL/Mini/Core One firmware)."""

from typing import Literal
from urllib.parse import quote

import httpx2 as httpx
from pydantic import SecretStr

from agent.modules.http_printer import (
    HttpParameters,
    HttpPrinterConfig,
    HttpPrinterModule,
    number,
    positive,
)

STATES = {
    "IDLE": "idle",
    "READY": "idle",
    "BUSY": "unknown",
    "PRINTING": "printing",
    "PAUSED": "paused",
    "ATTENTION": "paused",
    "FINISHED": "completed",
    "STOPPED": "cancelled",
    "ERROR": "error",
}


class PrusaLinkParameters(HttpParameters):
    """API key (newer firmware) or HTTP digest login (user `maker`)."""

    username: str | None = None
    password: SecretStr | None = None
    storage: Literal["usb", "local"] = "usb"


class PrusaLinkConfig(HttpPrinterConfig):
    provider_parms: PrusaLinkParameters


class PrusaLinkModule(HttpPrinterModule):
    plugin = "prusalink"
    parameters_model = PrusaLinkParameters

    def auth(self):
        if self.parameters.username and self.parameters.password:
            return httpx.DigestAuth(
                self.parameters.username, self.parameters.password.get_secret_value()
            )
        return None

    async def read_identity(self):
        version = await self.get_json("/api/version") or {}
        info = await self.get_json("/api/v1/info", allow=(404,)) or {}
        return self.identity(
            name=str(info.get("hostname") or version.get("hostname") or "")[:256]
            or None,
            model=str(version.get("printer_type") or info.get("printer_type") or "")[
                :256
            ]
            or None,
            firmware_version=str(
                version.get("firmware") or version.get("server") or ""
            )[:256]
            or None,
        )

    async def read_state(self):
        status = await self.get_json("/api/v1/status") or {}
        printer = status.get("printer") or {}
        job = await self.get_json("/api/v1/job", allow=(204,)) or {}
        raw = printer.get("state")
        state = STATES.get(raw, "unknown") if isinstance(raw, str) else "unknown"
        file = job.get("file") or {}
        filename = file.get("display_name") or file.get("name")
        progress = number(job.get("progress"))
        elapsed = positive(job.get("time_printing"))
        left = positive(job.get("time_remaining"))
        temperatures = [
            {
                "name": name,
                "current": number(printer.get(f"temp_{source}")),
                "target": number(printer.get(f"target_{source}")),
            }
            for name, source in (("nozzle", "nozzle"), ("bed", "bed"))
            if f"temp_{source}" in printer
        ]
        return self.state(
            state=state,
            message="Printer needs attention" if raw == "ATTENTION" else None,
            filename=str(filename)[:1024] if filename else None,
            progress=max(0.0, min(1.0, progress / 100))
            if progress is not None
            else None,
            print_duration=elapsed,
            estimated_duration=elapsed + left
            if elapsed is not None and left is not None
            else None,
            temperatures=temperatures,
        )

    async def _job_id(self) -> int:
        job = await self.get_json("/api/v1/job", allow=(204,))
        if not job or "id" not in job:
            raise ValueError("No active job")
        return int(job["id"])

    async def control(self, action: str) -> None:
        job = await self._job_id()
        if action == "cancel":
            response = await self.request("DELETE", f"/api/v1/job/{job}")
        else:
            response = await self.request("PUT", f"/api/v1/job/{job}/{action}")
        response.raise_for_status()

    async def upload(self, filename: str, content: bytes, start: bool) -> dict:
        storage = self.parameters.storage
        response = await self.request(
            "PUT",
            f"/api/v1/files/{storage}/{quote(filename)}",
            content=content,
            headers={
                "Content-Type": "application/octet-stream",
                "Overwrite": "?1",
                "Print-After-Upload": "?1" if start else "?0",
            },
            timeout=1800,
        )
        response.raise_for_status()
        return {"filename": filename, "started": start}

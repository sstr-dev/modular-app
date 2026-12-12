"""Upload a station firmware to the server and optionally install it over the air.

As a PlatformIO target (builds first):

    pio run -e esp32s3 -t upload_server

Standalone (an existing image):

    python scripts/upload_server.py .pio/build/esp32s3/firmware.bin --update all

Settings come from environment variables or `.env.server` next to
platformio.ini (KEY=VALUE lines, ignored by git; environment wins):

    STATION_SERVER_URL   e.g. http://localhost:8000
    STATION_API_KEY      API key of a superuser (Settings -> API keys)
    STATION_UPDATE       optional: device names or ids (comma separated) or
                         "all" (every online station this image fits)
    STATION_UPDATE_WAIT  seconds to wait for the result (default 600, 0: no wait)
    STATION_NOTES        optional notes for the firmware file

Only the standard library is used (PlatformIO's Python has nothing else).
See docs/guide/devices.md "Firmware updates".
"""

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ENV_FILE = ".env.server"
TIMEOUT_S = 60
POLL_S = 5
DEFAULT_WAIT_S = 600


class UploadError(Exception):
    pass


def load_settings(project_dir: Path) -> dict[str, str]:
    settings: dict[str, str] = {}
    path = project_dir / ENV_FILE
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                settings[key.strip()] = value.strip().strip("'\"")
    for key in (
        "STATION_SERVER_URL",
        "STATION_API_KEY",
        "STATION_UPDATE",
        "STATION_UPDATE_WAIT",
        "STATION_NOTES",
    ):
        if os.environ.get(key):
            settings[key] = os.environ[key]
    return settings


class Server:
    def __init__(self, url: str, api_key: str):
        url = url.strip().rstrip("/")
        if url.endswith("/api/v1"):
            url = url[: -len("/api/v1")]
        if not url.startswith(("http://", "https://")):
            raise UploadError("STATION_SERVER_URL must start with http:// or https://")
        self.base = url + "/api/v1"
        self.api_key = api_key

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str = "application/json",
    ) -> tuple[int, object]:
        headers = {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
            "User-Agent": "station-firmware-upload",
        }
        if body is not None:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            self.base + path, data=body, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as answer:
                return answer.status, _json(answer.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _json(exc.read())
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise UploadError(
                f"Server not reachable at {self.base}: {reason}"
            ) from None

    def get(self, path: str) -> object:
        status, data = self.request("GET", path)
        if status != 200:
            raise UploadError(f"GET {path}: {detail(status, data)}")
        return data


def _json(raw: bytes) -> object:
    try:
        return json.loads(raw or b"null")
    except ValueError:
        return None


def detail(status: int, data: object) -> str:
    """The server's error text ({"detail": "..."} or validation errors)."""
    text = data.get("detail") if isinstance(data, dict) else None
    if isinstance(text, list):
        text = "; ".join(str(item.get("msg", item)) for item in text if item)
    return f"HTTP {status}" + (f": {text}" if text else "")


def multipart(image: Path, fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{image.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
        + image.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload(server: Server, image: Path, notes: str) -> dict:
    """Upload the image; an identical image uploaded before is reused."""
    body, content_type = multipart(image, {"notes": notes} if notes else {})
    status, data = server.request("POST", "/devices/firmware", body, content_type)
    if status == 201 and isinstance(data, dict):
        print(
            f"Uploaded {data['version']} for {data['chip']}"
            f" ({data['size']} bytes, sha256 {data['sha256'][:12]}...)"
        )
        return data
    if status == 409 and "already uploaded as" in detail(status, data):
        sha256 = hashlib.sha256(image.read_bytes()).hexdigest()
        for item in server.get("/devices/firmware?limit=100") or []:
            if isinstance(item, dict) and item.get("sha256") == sha256:
                print(f"Already uploaded: {item['version']} for {item['chip']}")
                return item
    raise UploadError(f"Upload failed: {detail(status, data)}")


def targets(server: Server, firmware: dict, wanted: str) -> list[dict]:
    devices = [
        item
        for item in server.get("/devices/?limit=100") or []
        if isinstance(item, dict)
    ]
    if wanted.strip().lower() == "all":
        chosen = [
            item
            for item in devices
            if item.get("online")
            and item.get("chip") == firmware["chip"]
            and "ota"
            in str((item.get("inventory") or {}).get("actions", "")).split(",")
            and item.get("firmware") != firmware["version"]
        ]
        if not chosen:
            print("No online station needs this firmware.")
        return chosen
    chosen = []
    for name in (part.strip() for part in wanted.split(",")):
        if not name:
            continue
        match = [d for d in devices if name in (d.get("id"), d.get("name"))]
        if not match:
            raise UploadError(f"No device named {name!r}")
        chosen.extend(match)
    return chosen


def start_updates(server: Server, firmware: dict, devices: list[dict]) -> list[dict]:
    started = []
    for device in devices:
        body = json.dumps({"firmware_id": firmware["id"]}).encode()
        status, data = server.request(
            "POST", f"/devices/{device['id']}/firmware-update", body
        )
        if status == 202:
            print(f"{device['name']}: update to {firmware['version']} sent")
            started.append(device)
        else:
            print(f"{device['name']}: not started ({detail(status, data)})")
    return started


def wait(server: Server, devices: list[dict], wait_s: int) -> bool:
    """Waits until every device reports done/failed; True if all are done."""
    pending = {device["id"]: device["name"] for device in devices}
    ok = True
    deadline = time.monotonic() + wait_s
    while pending and time.monotonic() < deadline:
        time.sleep(POLL_S)
        for device_id, name in list(pending.items()):
            update = (server.get(f"/devices/{device_id}") or {}).get("update") or {}
            if update.get("state") == "done":
                print(f"{name}: running {update.get('version')}")
                del pending[device_id]
            elif update.get("state") == "failed":
                print(f"{name}: update failed ({update.get('error') or 'no reason'})")
                del pending[device_id]
                ok = False
    for name in pending.values():
        print(f"{name}: no result after {wait_s} s (see Administration > Devices)")
        ok = False
    return ok


def run(image: Path, project_dir: Path, update: str | None = None) -> int:
    settings = load_settings(project_dir)
    if update is not None:
        settings["STATION_UPDATE"] = update
    try:
        if not image.is_file():
            raise UploadError(f"No firmware image at {image}")
        url = settings.get("STATION_SERVER_URL", "")
        key = settings.get("STATION_API_KEY", "")
        if not url or not key:
            raise UploadError(
                f"Set STATION_SERVER_URL and STATION_API_KEY "
                f"(environment or {project_dir / ENV_FILE})"
            )
        server = Server(url, key)
        firmware = upload(server, image, settings.get("STATION_NOTES", ""))
        wanted = settings.get("STATION_UPDATE", "").strip()
        if not wanted:
            return 0
        started = start_updates(server, firmware, targets(server, firmware, wanted))
        wait_s = int(settings.get("STATION_UPDATE_WAIT") or DEFAULT_WAIT_S)
        if not started or wait_s <= 0:
            return 0 if started or wanted.lower() == "all" else 1
        return 0 if wait(server, started, wait_s) else 1
    except UploadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except ValueError:
        print("Error: STATION_UPDATE_WAIT must be a number of seconds", file=sys.stderr)
        return 1


try:
    _scons_import = Import  # type: ignore[name-defined]  # noqa: F821 (PlatformIO/SCons)
except NameError:
    if __name__ == "__main__":
        import argparse

        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("image", type=Path, help="firmware.bin (app image)")
        parser.add_argument(
            "--update", help='device names/ids (comma separated) or "all"'
        )
        args = parser.parse_args()
        sys.exit(run(args.image, Path(__file__).resolve().parent.parent, args.update))
else:
    Import("env")  # type: ignore[name-defined]  # noqa: F821
    pio_env = env  # type: ignore[name-defined]  # noqa: F821

    def _upload_action(target, source, env):
        return run(Path(str(source[0])), Path(env.subst("$PROJECT_DIR")))

    pio_env.AddCustomTarget(
        name="upload_server",
        dependencies="$BUILD_DIR/${PROGNAME}.bin",
        actions=[_upload_action],
        title="Upload to server",
        description="Upload firmware.bin to the server (and update stations, STATION_UPDATE)",
    )

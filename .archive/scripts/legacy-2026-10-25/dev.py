"""Manage local Linux development processes without trusting stale PID files."""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx2
from celery.utils.nodenames import default_nodename, host_format

from app.config.settings import Settings
from app.tasks.celery_app import create_celery

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".run"
SERVICES = {
    "api": "app.api.fastapi.main",
    "worker": "app.workers.main",
    "agent": "app.agents.example",
}


def identity(pid: int) -> str | None:
    """Use Linux process start ticks to detect PID reuse, excluding zombie processes."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return fields[19] if fields[0] != "Z" else None
    except FileNotFoundError, ProcessLookupError:
        return None


def running(name: str) -> int | None:
    """Return a live PID only if its start time matches the saved ownership record."""
    path = RUN / f"{name}.json"
    if not path.exists():
        return None
    record = json.loads(path.read_text())
    pid = int(record["pid"])
    return pid if identity(pid) == record["identity"] else None


def launch(name: str) -> None:
    """Detach a process group and retain an ownership record and separate log file."""
    if running(name):
        return
    with (RUN / f"{name}.log").open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", SERVICES[name]],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    token = identity(process.pid)
    if token is None:
        raise RuntimeError(f"{name} exited immediately; inspect .run/{name}.log")
    (RUN / f"{name}.json").write_text(json.dumps({"pid": process.pid, "identity": token}))


def stop_process(name: str) -> None:
    """Terminate the owned process group, allowing Celery a warm shutdown first."""
    pid = running(name)
    if pid:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + 15
        while running(name) and time.monotonic() < deadline:
            time.sleep(0.1)
        if running(name):
            os.killpg(pid, signal.SIGKILL)
    (RUN / f"{name}.json").unlink(missing_ok=True)


def compose(*arguments: str) -> None:
    """Run the configured Compose command without shell interpolation."""
    subprocess.run([*Settings().compose_command, *arguments], cwd=ROOT, check=True)


def wait_api(settings: Settings) -> None:
    """Check both the owned process and HTTP readiness within a bounded startup window."""
    host = "127.0.0.1" if settings.api_host == "0.0.0.0" else settings.api_host
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not running("api"):
            raise RuntimeError("API exited; inspect .run/api.log")
        try:
            response = httpx2.get(f"http://{host}:{settings.api_port}/health", timeout=1)
            if response.status_code == 200:
                return
        except httpx2.HTTPError:
            pass  # Bounded startup polling; failure is raised at the deadline.
        time.sleep(0.2)
    raise RuntimeError("API readiness timeout; inspect .run/api.log")


def wait_worker(settings: Settings) -> None:
    """Require a Celery control response from the explicitly named development worker."""
    application = create_celery(settings)
    expected_name = host_format(default_nodename(settings.worker_name))
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if not running("worker"):
                raise RuntimeError("Worker exited; inspect .run/worker.log")
            replies = application.control.ping(destination=[expected_name], timeout=1)
            if any(expected_name in reply for reply in replies):
                return
        raise RuntimeError("Worker readiness timeout; inspect .run/worker.log")
    finally:
        application.close()


def targets(arguments: list[str]) -> set[str]:
    """Parse comma/space-separated components; omitted selection means the full stack."""
    if not arguments:
        return {*SERVICES, "containers"}
    selected = {part.strip() for argument in arguments for part in argument.split(",")}
    selected.discard("")
    if not selected or selected - {*SERVICES, "containers"}:
        raise SystemExit("Select containers, api, worker or agent (commas or spaces allowed)")
    return selected


def start(settings: Settings, selected: set[str]) -> None:
    """Start only selected components, in dependency order, without adding dependencies."""
    if "containers" in selected:
        compose("up", "-d", "valkey")
    if settings.auto_migrate and selected & {"api", "worker"}:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)
    started: list[str] = []
    try:
        for name in ("worker", "api", "agent"):
            if name not in selected:
                continue
            if not running(name):
                started.append(name)
                launch(name)
            if name == "worker":
                wait_worker(settings)
            elif name == "api":
                wait_api(settings)
        if "agent" in selected:
            time.sleep(0.2)
            if not running("agent"):
                raise RuntimeError("Agent exited; inspect .run/agent.log")
    except BaseException:
        for name in reversed(started):
            stop_process(name)
        raise
    if "api" in selected:
        print(f"Ready: http://{settings.api_host}:{settings.api_port}")
    else:
        print("Ready: " + ", ".join(sorted(selected)))


def stop(selected: set[str]) -> None:
    """Stop only owned processes and Compose services, preserving all volumes."""
    for name in ("agent", "api", "worker"):
        if name in selected:
            stop_process(name)
    if "containers" in selected:
        compose("stop", "valkey")


def status(selected: set[str]) -> None:
    """Report process liveness and infrastructure status; fail if any process is absent."""
    healthy = True
    for name in SERVICES:
        if name not in selected:
            continue
        pid = running(name)
        print(f"{name}: {'running (PID ' + str(pid) + ')' if pid else 'stopped'}")
        healthy = healthy and pid is not None
    if "containers" in selected:
        compose("ps")
    if not healthy:
        raise SystemExit(1)


def main() -> None:
    """Serialize lifecycle commands with a lock; keep log following outside the lock."""
    if len(sys.argv) < 2:
        raise SystemExit(
            "Usage: dev.py start|stop|restart|status [containers,api,worker,agent]; logs [service]"
        )
    RUN.mkdir(exist_ok=True)
    command = sys.argv[1]
    if command == "logs":
        name = sys.argv[2] if len(sys.argv) > 2 else "all"
        if name == "valkey":
            compose("logs", "--tail=100", "-f", "valkey")
            return
        if name not in {*SERVICES, "all"}:
            raise SystemExit("Unknown service")
        paths = [RUN / f"{service}.log" for service in SERVICES if name in (service, "all")]
        subprocess.run(["tail", "-n", "100", "-F", *(str(path) for path in paths)], check=True)
        return
    selected = targets(sys.argv[2:])
    with (RUN / "manager.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if command == "start":
            start(Settings(), selected)
        elif command == "stop":
            stop(selected)
        elif command == "restart":
            stop(selected)
            start(Settings(), selected)
        elif command == "status":
            status(selected)
        else:
            raise SystemExit("Unknown command")


if __name__ == "__main__":
    main()

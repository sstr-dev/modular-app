#!/usr/bin/env python3
"""Manage this checkout's local Linux processes using only the standard library."""

import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".run" / "processes"
ORDER = ("worker", "monitor", "api", "frontend", "beat")


def identity(pid: int) -> str | None:
    """Detect reboot, PID reuse and zombie processes without trusting PID alone."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] == "Z" or os.getsid(pid) != pid:
            return None
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{fields[19]}"
    except (OSError, IndexError):
        return None


def running(name: str) -> int | None:
    try:
        record = json.loads((RUN / f"{name}.json").read_text())
        pid = record["pid"]
        if type(pid) is not int or pid <= 1:
            return None
        token = identity(pid)
        return pid if token is not None and token == record["identity"] else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def command(name: str) -> tuple[list[str], Path]:
    python = ROOT / ".venv" / "bin" / "python"
    if name == "frontend":
        bun = shutil.which("bun")
        if not bun:
            raise RuntimeError(
                "bun is unavailable; install frontend requirements first"
            )
        return [
            bun,
            "run",
            "dev",
            "--host",
            "127.0.0.1",
            "--port",
            "5173",
            "--strictPort",
        ], ROOT / "frontend"
    if not python.is_file():
        raise RuntimeError(
            "Workspace .venv is missing; install backend requirements first"
        )
    modules = {
        "worker": "app.workers.main",
        "beat": "app.workers.beat",
        "monitor": "app.workers.event_monitor",
    }
    args = [str(python), "-m"]
    if name == "api":
        args += ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]
    else:
        args += [modules[name]]
    return args, ROOT / "backend"


def start(name: str) -> None:
    pid = running(name)
    if pid:
        print(f"{name}: already running (pid {pid})")
        return
    args, cwd = command(name)
    with (RUN / f"{name}.log").open("ab") as log:
        process = subprocess.Popen(
            args,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
    token = identity(process.pid)
    record = RUN / f"{name}.json"
    try:
        if token is None:
            raise RuntimeError(f"{name}: exited immediately; inspect {name}.log")
        temporary = record.with_suffix(".tmp")
        temporary.write_text(json.dumps({"pid": process.pid, "identity": token}))
        temporary.replace(record)
    except Exception:
        if process.poll() is None:
            process.terminate()
        raise
    time.sleep(0.3)
    if process.poll() is not None:
        record.unlink(missing_ok=True)
        raise RuntimeError(
            f"{name}: exited during startup; inspect {RUN / (name + '.log')}"
        )
    print(f"{name}: started (pid {process.pid}); readiness is not checked")


def stop(name: str, timeout: float) -> None:
    pid = running(name)
    record = RUN / f"{name}.json"
    if pid is None:
        record.unlink(missing_ok=True)
        print(f"{name}: not running")
        return
    try:
        if name == "frontend":
            os.killpg(pid, signal.SIGTERM)
        else:
            # Celery/uvicorn own their children and handle graceful shutdown.
            os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + timeout
    while running(name) and time.monotonic() < deadline:
        time.sleep(0.1)
    if running(name):
        raise RuntimeError(
            f"{name}: still stopping after {timeout:g}s; PID retained, no forced kill"
        )
    record.unlink(missing_ok=True)
    print(f"{name}: stopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("start", "stop", "restart", "status", "logs")
    )
    parser.add_argument(
        "services", nargs="*", help="api worker beat monitor frontend, or all"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30,
        help="Graceful stop timeout in seconds (default: 30)",
    )
    parser.add_argument(
        "--lines", type=int, default=100, help="Log tail length (default: 100)"
    )
    parser.add_argument(
        "--follow", "-f", action="store_true", help="Follow logs until Ctrl+C"
    )
    args = parser.parse_args(argv)
    if not sys.platform.startswith("linux"):
        parser.error("Process ownership checks currently require Linux /proc")
    if not 0 < args.timeout <= 3600 or args.lines < 0:
        parser.error("Use a timeout in (0, 3600] and nonnegative log line count")
    names = args.services or (["all"] if args.action in {"status", "logs"} else [])
    if not names or any(name not in (*ORDER, "all") for name in names):
        parser.error("Select api, worker, beat, monitor, frontend, or all")
    if "all" in names and len(names) != 1:
        parser.error("Use all by itself")
    selected = [name for name in ORDER if "all" in names or name in names]
    RUN.mkdir(parents=True, exist_ok=True)
    if args.action == "logs":
        paths = [RUN / f"{name}.log" for name in selected]
        for path in paths:
            if not path.exists():
                print(f"{path.stem}: no log yet", flush=True)
        paths = [str(path) for path in paths if path.exists()]
        if not paths:
            return 0
        try:
            return subprocess.call(
                [
                    "tail",
                    "-n",
                    str(args.lines),
                    *(["-F"] if args.follow else []),
                    "--",
                    *paths,
                ]
            )
        except KeyboardInterrupt:
            return 0
    if args.action == "status":
        missing = False
        for name in selected:
            pid = running(name)
            print(f"{name}: running (pid {pid})" if pid else f"{name}: stopped")
            missing |= pid is None
        return int(missing)
    with (RUN / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if args.action in {"start", "restart"}:
                # Reject missing executables before stopping any selected service.
                for name in selected:
                    command(name)
            if args.action in {"stop", "restart"}:
                for name in reversed(selected):
                    stop(name, args.timeout)
            if args.action in {"start", "restart"}:
                for name in selected:
                    start(name)
        except (OSError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr)
            # A failed stop aborts restart before any new process is launched.
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

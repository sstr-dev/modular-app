"""Opt-in real Valkey/Celery routing test; all services and data are temporary."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
from redis import Redis

from app.api.fastapi.factory import create_app
from app.config.settings import Settings


def wait_until(function: Any, timeout: float = 30) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = function()
        if result:
            return result
        time.sleep(0.2)
    raise AssertionError("Timed out waiting for worker state")


def main() -> None:
    name = f"modular-integration-{uuid4().hex[:12]}"
    workers: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryDirectory(prefix="modular-workers-") as directory:
        log_path = Path(directory) / "workers.log"
        try:
            subprocess.run(
                [
                    "podman",
                    "run",
                    "--detach",
                    "--rm",
                    "--name",
                    name,
                    "--publish",
                    "127.0.0.1::6379",
                    "docker.io/valkey/valkey:8.1.3-alpine",
                    "valkey-server",
                    "--save",
                    "",
                    "--appendonly",
                    "no",
                ],
                check=True,
                capture_output=True,
            )
            address = subprocess.check_output(["podman", "port", name, "6379"], text=True).strip()
            port = int(address.rsplit(":", 1)[1])

            def url(database: int) -> str:
                return f"redis://127.0.0.1:{port}/{database}"

            redis = Redis.from_url(url(0))

            def ready() -> bool:
                try:
                    return bool(redis.ping())
                except ConnectionError:
                    return False

            wait_until(ready)
            settings = Settings(
                _env_file=None,
                modules=("app.modules.tasks.module",),
                database_url=f"sqlite+aiosqlite:///{directory}/unused.db",
                celery_broker_url=url(0),
                celery_result_backend=url(1),
                events_url=url(2),
                worker_registry_url=url(3),
                task_tracking_url=url(4),
                task_tracking_backend="redis",
                events_enabled=False,
                serve_frontend=False,
                mount_flask=False,
                worker_heartbeat_seconds=1,
                worker_ttl_seconds=3,
                task_routes={"app.tasks.reverse": {"queue": "routing"}},
            )
            base = os.environ.copy()
            base.update(
                {
                    key.upper(): str(value)
                    for key, value in {
                        "database_url": settings.database_url,
                        "celery_broker_url": url(0),
                        "celery_result_backend": url(1),
                        "events_url": url(2),
                        "worker_registry_url": url(3),
                        "task_tracking_url": url(4),
                        "task_tracking_backend": "redis",
                        "worker_heartbeat_seconds": 1,
                        "worker_ttl_seconds": 3,
                        "worker_concurrency": 2,
                        "events_enabled": "false",
                        "serve_frontend": "false",
                        "mount_flask": "false",
                        "worker_registry_enabled": "true",
                        "worker_metadata_persist": "false",
                        "app_modules": '["app.modules.tasks.module"]',
                        "task_routes": json.dumps(settings.task_routes),
                    }.items()
                }
            )
            with log_path.open("wb") as log:
                for label, context, queue, tasks in (
                    (
                        "primary",
                        "worker",
                        "celery",
                        ["app.tasks.example", "app.tasks.add", "app.tasks.progress"],
                    ),
                    ("routing", "fastapi", "routing", ["app.tasks.reverse"]),
                    ("flask", "flask", "flask", ["app.tasks.add"]),
                ):
                    env = {
                        **base,
                        "WORKER_NAME": f"{label}@%h",
                        "WORKER_CONTEXT": context,
                        "WORKER_QUEUES": json.dumps([queue]),
                        "WORKER_TASKS": json.dumps(tasks),
                    }
                    workers.append(
                        subprocess.Popen(
                            [sys.executable, "-m", "app.workers.main"],
                            env=env,
                            stdout=log,
                            stderr=log,
                        )
                    )
                with TestClient(create_app(settings)) as client:

                    def registered() -> Any:
                        items = client.get("/api/v1/workers").json()["items"]
                        return items if len(items) == 3 else None

                    registrations = wait_until(registered)
                    for item in registrations:
                        if item["name"].startswith("routing"):
                            assert item["task_types"] == ["app.tasks.reverse"]
                    identifiers = []
                    for kind, payload in (
                        ("add", {"a": 2, "b": 3}),
                        ("reverse", {"text": "abc"}),
                        ("progress", {"steps": 3, "delay_seconds": 0.1, "report_progress": True}),
                    ):
                        response = client.post(f"/api/v1/tasks/{kind}", json=payload)
                        assert response.status_code == 202, response.text
                        identifiers.append(response.json()["id"])

                    def completed() -> Any:
                        records = [
                            client.get(f"/api/v1/tasks/{identifier}").json()
                            for identifier in identifiers
                        ]
                        return (
                            records if all(row["status"] == "SUCCESS" for row in records) else None
                        )

                    records = wait_until(completed)
                    assert records[0]["result"]["sum"] == 5
                    assert records[1]["result"]["message"] == "cba"
                    assert records[2]["progress"] == 100
                    assert records[2]["result"]["sum_squares"] == 14
                    assert records[0]["worker_name"].startswith("primary")
                    assert records[1]["worker_name"].startswith("routing")
                    settings.task_routes["app.tasks.add"] = {"queue": "flask"}
                    with TestClient(create_app(settings)) as flask_client:
                        task = flask_client.post("/api/v1/tasks/add", json={"a": 7, "b": 8}).json()

                        def flask_finished() -> Any:
                            result = flask_client.get(f"/api/v1/tasks/{task['id']}").json()
                            return result if result["status"] == "SUCCESS" else None

                        result = wait_until(flask_finished)
                        assert (
                            result["worker_name"].startswith("flask")
                            and result["result"]["sum"] == 15
                        )
                    workers[1].terminate()
                    workers[1].wait(timeout=15)
                    wait_until(lambda: len(client.get("/api/v1/workers").json()["items"]) == 2)
                    all_workers = client.get("/api/v1/workers?active_only=false").json()["items"]
                    assert len(all_workers) == 3
                    assert (
                        next(item for item in all_workers if item["name"].startswith("routing"))[
                            "state"
                        ]
                        == "OFFLINE"
                    )
                    print(
                        "PASS real Redis tracking, routing, progress, "
                        "worker/Flask/FastAPI contexts and offline filtering"
                    )
        except BaseException:
            if log_path.exists():
                print(log_path.read_text()[-6000:], file=sys.stderr)
            raise
        finally:
            for process in workers:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            subprocess.run(["podman", "rm", "--force", name], capture_output=True)


if __name__ == "__main__":
    main()

"""Check a running stack through public HTTP and WebSocket interfaces."""

import asyncio
import time
from uuid import UUID

import httpx2
from websockets.asyncio.client import connect

from app.api.websocket.schemas import ClientEnvelope, MessageType, ServerEnvelope
from app.config.settings import Settings
from app.modules.tasks.domain import TaskStatus
from app.modules.tasks.schemas import TaskResponse


async def check_controls(client: httpx2.AsyncClient) -> None:
    """Exercise real list, running cancellation and a new retry through public APIs."""
    response = await client.post(
        "/api/v1/tasks/example", json={"message": "control check", "duration_seconds": 3}
    )
    response.raise_for_status()
    original = TaskResponse.model_validate(response.json())
    async with asyncio.timeout(15):
        while True:
            response = await client.get(f"/api/v1/tasks/{original.id}")
            response.raise_for_status()
            if response.json()["status"] == TaskStatus.STARTED:
                break
            await asyncio.sleep(0.1)
    cancelled = await client.post(f"/api/v1/tasks/{original.id}/cancel")
    cancelled.raise_for_status()
    if cancelled.json()["status"] != TaskStatus.CANCELLED:
        raise RuntimeError("Task was not cancelled")
    retry = await client.post(f"/api/v1/tasks/{original.id}/retry")
    retry.raise_for_status()
    attempt = TaskResponse.model_validate(retry.json())
    if attempt.id == original.id or attempt.payload != original.payload:
        raise RuntimeError("Retry did not preserve input in a new attempt")
    async with asyncio.timeout(20):
        while True:
            response = await client.get(f"/api/v1/tasks/{attempt.id}")
            response.raise_for_status()
            state = response.json()["status"]
            if state == TaskStatus.SUCCESS:
                break
            if state in (TaskStatus.FAILURE, TaskStatus.CANCELLED):
                raise RuntimeError("Retried task failed")
            await asyncio.sleep(0.1)
    original_status = await client.get(f"/api/v1/tasks/{original.id}")
    original_status.raise_for_status()
    if original_status.json()["status"] != TaskStatus.CANCELLED:
        raise RuntimeError("Worker overwrote cancellation")
    page = await client.get("/api/v1/tasks?status=CANCELLED&limit=100")
    page.raise_for_status()
    if str(original.id) not in {item["id"] for item in page.json()["items"]}:
        raise RuntimeError("Cancelled task missing from filtered history")


async def smoke(settings: Settings) -> UUID:
    """Require a real worker result and its live event, retaining the task for inspection."""
    host = "127.0.0.1" if settings.api_host == "0.0.0.0" else settings.api_host
    async with (
        httpx2.AsyncClient(base_url=f"http://{host}:{settings.api_port}", timeout=5) as client,
        connect(settings.agent_url, open_timeout=5) as websocket,
    ):
        for path in (
            "/",
            "/health",
            "/api/v1/status",
            "/legacy/health",
            "/docs",
            "/static/css/app.css",
        ):
            response = await client.get(path)
            response.raise_for_status()
        await websocket.send(ClientEnvelope(type=MessageType.HELLO).model_dump_json())
        welcome = ServerEnvelope.model_validate_json(await asyncio.wait_for(websocket.recv(), 5))
        if welcome.type != MessageType.WELCOME:
            raise RuntimeError("WebSocket handshake failed")
        response = await client.post("/api/v1/tasks/example", json={"message": "smoke test"})
        response.raise_for_status()
        record = TaskResponse.model_validate(response.json())
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            status = await client.get(f"/api/v1/tasks/{record.id}")
            status.raise_for_status()
            record = TaskResponse.model_validate(status.json())
            if record.status in (TaskStatus.SUCCESS, TaskStatus.FAILURE):
                break
            await asyncio.sleep(0.1)
        if record.status != TaskStatus.SUCCESS or record.result is None:
            raise RuntimeError(f"Task did not succeed: {record.id}, {record.status}")
        if record.worker_id is None or not record.worker_name:
            raise RuntimeError("Completed task has no worker attribution")
        registrations = await client.get("/api/v1/workers")
        registrations.raise_for_status()
        matching_worker = next(
            (
                worker
                for worker in registrations.json()["items"]
                if worker["id"] == str(record.worker_id)
            ),
            None,
        )
        if matching_worker is None or matching_worker["name"] != record.worker_name:
            raise RuntimeError("Task worker does not match its registration")
        if matching_worker["state"] == "OFFLINE":
            raise RuntimeError("Executing worker has no live heartbeat lease")
        if record.result.message != "SMOKE TEST":
            raise RuntimeError("Unexpected worker result")
        async with asyncio.timeout(5):
            while True:
                envelope = ServerEnvelope.model_validate_json(await websocket.recv())
                if (
                    envelope.event
                    and envelope.event.task_id == record.id
                    and envelope.event.status == TaskStatus.SUCCESS
                ):
                    break
        await check_controls(client)
        return record.id


if __name__ == "__main__":
    task_id = asyncio.run(smoke(Settings()))
    print(
        "PASS: HTTP, Flask, frontend, Celery, persistence, WebSocket, worker attribution, "
        f"list, cancel and retry ({task_id})"
    )

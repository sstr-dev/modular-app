"""Device job queue (long poll); kept for device actions without a local API."""

import asyncio
import uuid

import pytest

from app.core.exceptions import DomainError
from app.modules.devices import service as devices_service
from tests.modules.devices.test_api import BASE, device_auth, pair

pytestmark = pytest.mark.anyio


async def test_job_result_timeout_and_ownership(client, superuser_token_headers, db):
    headers = superuser_token_headers
    device_id, token = await pair(client, headers, "Bench station")
    _other_id, other_token = await pair(client, headers, "Other station")

    async def fail_once():
        job = (
            await client.post(
                BASE + "/jobs/next", headers=device_auth(token), json={"wait_s": 5}
            )
        ).json()
        assert job["action"] == "nfc.read"
        foreign = await client.post(
            f"{BASE}/jobs/{job['id']}/result",
            headers=device_auth(other_token),
            json={"ok": True},
        )
        assert foreign.status_code == 404
        await client.post(
            f"{BASE}/jobs/{job['id']}/result",
            headers=device_auth(token),
            json={"ok": False, "error": "No tag on the reader"},
        )
        again = await client.post(
            f"{BASE}/jobs/{job['id']}/result",
            headers=device_auth(token),
            json={"ok": True},
        )
        assert again.status_code == 409

    async def run(timeout: float):
        return await devices_service.run_job(
            db, uuid.UUID(device_id), "nfc.read", {}, timeout
        )

    with pytest.raises(DomainError) as failed:
        await asyncio.gather(run(5), fail_once())
    assert failed.value.status_code == 409
    assert failed.value.detail == "No tag on the reader"

    with pytest.raises(DomainError) as late:
        await run(0.5)
    assert late.value.status_code == 504
    # The expired job is not handed out later.
    response = await client.post(
        BASE + "/jobs/next", headers=device_auth(token), json={"wait_s": 0}
    )
    assert response.status_code == 200 and response.json() is None

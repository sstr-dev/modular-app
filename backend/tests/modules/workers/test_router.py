from unittest.mock import Mock

import pytest

from app.modules.workers import store

pytestmark = pytest.mark.anyio


async def test_revoke_requires_superuser(
    client, normal_user_token_headers, monkeypatch
):
    tracking = Mock()
    monkeypatch.setattr(store, "read_task", tracking)
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await client.post(
            "/api/v1/workers/revoke", headers=headers, json={"task_id": "task"}
        )
        assert response.status_code == status
    tracking.assert_not_called()


async def test_revoke_missing_task_returns_404(
    client, superuser_token_headers, monkeypatch
):
    monkeypatch.setattr(store, "read_task", Mock(return_value=None))
    response = await client.post(
        "/api/v1/workers/revoke",
        headers=superuser_token_headers,
        json={"task_id": "missing"},
    )
    assert response.status_code == 404


async def test_task_detail_requires_superuser(
    client, normal_user_token_headers, monkeypatch
):
    tracking = Mock()
    monkeypatch.setattr(store, "read_task", tracking)
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await client.get("/api/v1/workers/tasks/task", headers=headers)
        assert response.status_code == status
    tracking.assert_not_called()


@pytest.mark.parametrize(
    "state,workers,expected",
    [
        ("active", [], "unknown"),
        ("active", [{"id": "worker", "state": "offline"}], "unknown"),
        ("active", [{"id": "worker", "state": "busy"}], "active"),
        ("succeeded", [], "succeeded"),
    ],
)
async def test_task_detail_state(
    client, superuser_token_headers, monkeypatch, state, workers, expected
):
    monkeypatch.setattr(
        store,
        "read_task",
        Mock(
            return_value={
                "id": "task",
                "name": "example",
                "state": state,
                "worker_id": "worker",
                "created_at": 1,
                "updated_at": 2,
                "payload": {"secret": "hidden"},
            }
        ),
    )
    monkeypatch.setattr(store, "read_workers", Mock(return_value=workers))
    response = await client.get(
        "/api/v1/workers/tasks/task", headers=superuser_token_headers
    )
    assert response.status_code == 200
    assert response.json()["state"] == expected
    assert "payload" not in response.json()


@pytest.mark.parametrize("unavailable,status", [(False, 404), (True, 503)])
async def test_task_detail_unavailable(
    client, superuser_token_headers, monkeypatch, unavailable, status
):
    from redis.exceptions import RedisError

    monkeypatch.setattr(
        store,
        "read_task",
        Mock(return_value=None, side_effect=RedisError() if unavailable else None),
    )
    response = await client.get(
        "/api/v1/workers/tasks/task", headers=superuser_token_headers
    )
    assert response.status_code == status

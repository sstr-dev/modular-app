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

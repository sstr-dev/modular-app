from unittest.mock import Mock

import pytest

from app.modules.notifications import service

pytestmark = pytest.mark.anyio
URL = "/api/v1/utils/test-email/"


async def test_test_email_requires_superuser(client, normal_user_token_headers):
    assert (
        await client.post(URL, params={"email_to": "test@example.com"})
    ).status_code == 401
    assert (
        await client.post(
            URL,
            params={"email_to": "test@example.com"},
            headers=normal_user_token_headers,
        )
    ).status_code == 403


async def test_test_email_renders_and_sends(
    client, superuser_token_headers, monkeypatch
):
    # Replace only SMTP delivery, preserving rendering and the route/service path.
    delivery = Mock()
    monkeypatch.setattr(service, "send_email", delivery)
    response = await client.post(
        URL, params={"email_to": "test@example.com"}, headers=superuser_token_headers
    )
    assert response.status_code == 201
    assert response.json() == {"message": "Test email sent"}
    delivery.assert_called_once()
    payload = delivery.call_args.kwargs
    assert payload["email_to"] == "test@example.com"
    assert "Test email" in payload["subject"]
    assert "test@example.com" in payload["html_content"]
    invalid = await client.post(
        URL, params={"email_to": "invalid"}, headers=superuser_token_headers
    )
    assert invalid.status_code == 422
    delivery.assert_called_once()

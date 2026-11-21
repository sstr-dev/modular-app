import pytest


@pytest.mark.anyio
async def test_health_is_public(client):
    response = await client.get("/api/v1/utils/health-check/")
    assert response.status_code == 200
    assert response.json() is True


@pytest.mark.anyio
async def test_version_needs_login(client):
    response = await client.get("/api/v1/utils/version")
    assert response.status_code == 401


@pytest.mark.anyio
async def test_version_reports_build(client, superuser_token_headers, monkeypatch):
    from app.core.config import get_app_settings

    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("APP_REVISION", "abc1234")
    get_app_settings.cache_clear()
    try:
        response = await client.get(
            "/api/v1/utils/version", headers=superuser_token_headers
        )
    finally:
        get_app_settings.cache_clear()
    assert response.status_code == 200
    assert response.json() == {"version": "1.2.3", "revision": "abc1234"}

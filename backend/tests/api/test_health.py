import pytest


@pytest.mark.anyio
async def test_health_is_public(client):
    response = await client.get("/api/v1/utils/health-check/")
    assert response.status_code == 200
    assert response.json() is True

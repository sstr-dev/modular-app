import pytest

from tests.modules.assets.test_assets import grant

pytestmark = pytest.mark.anyio

URL = "/api/v1/graph-layouts"
LAYOUT = {"positions": {"a": {"x": 10, "y": 20.5}, "b": {"x": -3, "y": 0}}}


async def switch(client, headers, on: bool):
    response = await client.put(
        "/api/v1/app-settings/sections/graphs",
        headers=headers,
        json={"values": {"server_layouts": on}},
    )
    assert response.status_code == 200, response.text


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    monkeypatch.delenv("GRAPH_SERVER_LAYOUTS", raising=False)


async def test_off_by_default(client, superuser_token_headers):
    headers = superuser_token_headers
    config = (await client.get(f"{URL}/config", headers=headers)).json()
    assert config == {"server": False}
    response = await client.put(f"{URL}/cmdb:all:grouped", headers=headers, json=LAYOUT)
    assert response.status_code == 409


async def test_save_read_reset(
    client, db, superuser_token_headers, normal_user_token_headers
):
    await switch(client, superuser_token_headers, True)
    user = normal_user_token_headers
    assert (await client.get(f"{URL}/config", headers=user)).json() == {"server": True}

    # No asset rights: neither read nor write
    assert (await client.get(f"{URL}/cmdb:all", headers=user)).status_code == 403
    await grant(db, "assets:read")
    empty = (await client.get(f"{URL}/cmdb:all", headers=user)).json()
    assert empty == {"view": "cmdb:all", "positions": {}, "updated_at": None,
                     "updated_by": None}  # fmt: skip
    assert (
        await client.put(f"{URL}/cmdb:all", headers=user, json=LAYOUT)
    ).status_code == 403

    saved = await client.put(
        f"{URL}/cmdb:all", headers=superuser_token_headers, json=LAYOUT
    )
    assert saved.status_code == 200, saved.text
    stored = (await client.get(f"{URL}/cmdb:all", headers=user)).json()
    assert stored["positions"] == {
        "a": {"x": 10.0, "y": 20.5},
        "b": {"x": -3.0, "y": 0.0},
    }
    assert stored["updated_by"] and stored["updated_at"]

    # Agents topology is for superusers only; unknown views and keys refused
    assert (await client.get(f"{URL}/agents", headers=user)).status_code == 403
    assert (
        await client.get(f"{URL}/agents", headers=superuser_token_headers)
    ).status_code == 200
    assert (await client.get(f"{URL}/printers:x", headers=user)).status_code == 404
    assert (await client.get(f"{URL}/Bad Key", headers=user)).status_code == 422
    bad = await client.put(
        f"{URL}/cmdb:all",
        headers={**superuser_token_headers, "content-type": "application/json"},
        content=b'{"positions": {"a": {"x": 2e7, "y": 0}}}',
    )
    assert bad.status_code == 422
    # Not JSON-representable input (inf) still answers 422, not 500
    infinite = await client.put(
        f"{URL}/cmdb:all",
        headers={**superuser_token_headers, "content-type": "application/json"},
        content=b'{"positions": {"a": {"x": 1e400, "y": -1e400}}}',
    )
    assert infinite.status_code == 422
    assert infinite.json()["detail"][0]["input"] == "inf"

    reset = await client.delete(f"{URL}/cmdb:all", headers=superuser_token_headers)
    assert reset.status_code == 200
    assert (await client.get(f"{URL}/cmdb:all", headers=user)).json()["positions"] == {}

    # Switched off again: reading still works, saving not
    await switch(client, superuser_token_headers, False)
    assert (
        await client.put(
            f"{URL}/cmdb:all", headers=superuser_token_headers, json=LAYOUT
        )
    ).status_code == 409

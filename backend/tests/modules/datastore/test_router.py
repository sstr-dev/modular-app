import pytest

pytestmark = pytest.mark.anyio
BASE = "/api/v1/datastore"


async def test_superuser_api(client, superuser_token_headers):
    client.headers.update(superuser_token_headers)
    response = await client.post(f"{BASE}/namespace", params={"namespace": "test"})
    assert response.status_code == 200
    for value in (None, {"list": [1, True]}, "updated"):
        response = await client.post(
            f"{BASE}/item", json={"namespace": "test", "key": "key", "value": value}
        )
        assert response.status_code == 200
        response = await client.get(
            f"{BASE}/item", params={"namespace": "test", "key": "key"}
        )
        assert response.json()["value"] == value
    assert (await client.get(f"{BASE}/list")).json() == {"namespaces": ["test"]}
    assert (await client.get(f"{BASE}/item", params={"namespace": "test"})).json()[
        "value"
    ] == {"key": "updated"}
    assert (
        await client.delete(f"{BASE}/item", params={"namespace": "test", "key": "key"})
    ).json() == {"count": 1}
    assert (
        await client.get(f"{BASE}/item", params={"namespace": "test", "key": "key"})
    ).status_code == 404
    assert (
        await client.post(
            f"{BASE}/item", json={"namespace": " ", "key": "key", "value": 1}
        )
    ).status_code == 422
    assert (
        await client.delete(f"{BASE}/namespace", params={"namespace": "test"})
    ).json() == {"count": 1}


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/list"),
        ("get", "/item"),
        ("post", "/item"),
        ("delete", "/item"),
        ("post", "/namespace"),
        ("delete", "/namespace"),
    ],
)
async def test_api_requires_superuser(client, normal_user_token_headers, method, path):
    assert (await client.request(method, BASE + path)).status_code == 401
    assert (
        await client.request(method, BASE + path, headers=normal_user_token_headers)
    ).status_code == 403

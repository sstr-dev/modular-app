from datetime import timedelta

import pytest

from app.modules.auth.service import create_access_token
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio
BASE = "/api/v1/notes/"


@pytest.fixture
async def writer_headers(db):
    user = User(email="notes-writer@example.com", hashed_password="unused")
    db.add(user)
    await db.flush()
    for action in ("read", "write", "delete"):
        permission = Permission(key=f"notes:{action}")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()
    return {
        "Authorization": f"Bearer {create_access_token(user.id, timedelta(minutes=5))}"
    }


async def test_private_notes_hidden_even_from_superuser(
    client, writer_headers, superuser_token_headers
):
    created = await client.post(BASE, headers=writer_headers, json={"title": "Private"})
    assert created.status_code == 201
    url = BASE + created.json()["id"]
    for method, body in (
        ("GET", None),
        ("PUT", {"title": "Stolen", "revision": 1}),
        ("DELETE", None),
    ):
        response = await client.request(
            method, url, headers=superuser_token_headers, json=body
        )
        assert response.status_code == 404
    listing = await client.get(BASE, headers=superuser_token_headers)
    assert listing.json() == {"data": [], "count": 0}
    assert (await client.get(url, headers=writer_headers)).json()["title"] == "Private"


async def test_shared_note_permissions_and_stale_revision(
    client, writer_headers, superuser_token_headers
):
    created = await client.post(
        BASE, headers=writer_headers, json={"title": "Shared", "is_shared": True}
    )
    assert created.status_code == 201
    url = BASE + created.json()["id"]
    update = {"title": "Edited", "is_shared": True, "revision": 1}
    response = await client.put(url, headers=superuser_token_headers, json=update)
    assert response.status_code == 200
    assert response.json()["revision"] == 2
    stale = await client.put(
        url, headers=writer_headers, json={**update, "title": "Stale"}
    )
    assert stale.status_code == 409
    assert (await client.get(url, headers=writer_headers)).json()["title"] == "Edited"
    visibility = await client.put(
        url,
        headers=superuser_token_headers,
        json={**update, "revision": 2, "is_shared": False},
    )
    assert visibility.status_code == 403
    assert (
        await client.delete(url, headers=superuser_token_headers)
    ).status_code == 403
    assert (await client.delete(url, headers=writer_headers)).status_code == 200
    assert (await client.get(url, headers=writer_headers)).status_code == 404


async def test_notes_require_permissions(client, normal_user_token_headers):
    assert (await client.get(BASE)).status_code == 401
    assert (
        await client.get(BASE, headers=normal_user_token_headers)
    ).status_code == 403
    assert (
        await client.post(
            BASE, headers=normal_user_token_headers, json={"title": "Denied"}
        )
    ).status_code == 403


async def test_notes_search_pagination_and_validation(client, writer_headers):
    for title in ("100% complete", "100 percent"):
        response = await client.post(
            BASE,
            headers=writer_headers,
            json={"title": title, "tags": [" a ", "a", ""]},
        )
        assert response.status_code == 201
        assert response.json()["tags"] == ["a"]
    result = await client.get(
        BASE, headers=writer_headers, params={"q": "%", "limit": 1}
    )
    assert result.json()["count"] == 1
    assert result.json()["data"][0]["title"] == "100% complete"
    result = await client.get(
        BASE, headers=writer_headers, params={"limit": 1, "skip": 1}
    )
    assert result.json()["count"] == 2
    assert len(result.json()["data"]) == 1
    assert (
        await client.post(BASE, headers=writer_headers, json={"title": "  "})
    ).status_code == 422

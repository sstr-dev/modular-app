import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import AsyncClient
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.modules.api_keys.models import ApiKey
from app.modules.audit.models import AuditLog
from app.modules.auth import service as auth_service
from app.modules.items.models import Item
from app.modules.users.models import User
from app.modules.users.schemas import UserPublic

pytestmark = pytest.mark.anyio
URL = f"{get_app_settings().API_V1_STR}/api-keys/"


async def test_api_key_lifecycle(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    response = await client.post(
        URL,
        headers=superuser_token_headers,
        json={
            "name": "Integration",
            "role": "read_only",
            "allowed_ips": "127.0.0.1/32",
        },
    )
    assert response.status_code == 200
    created = response.json()
    key_id, raw_key = created["id"], created["key"]
    assert "hashed_key" not in created
    headers = {"X-API-Key": raw_key}

    listing = await client.get(URL, headers=superuser_token_headers)
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    public_key = listing.json()["data"][0]
    assert "key" not in public_key and "hashed_key" not in public_key
    owner_id = uuid.UUID(public_key["user_id"])
    owner = await db.get(User, owner_id)
    assert owner and owner.is_service_account and not owner.password_login_enabled
    UserPublic.model_validate(owner)

    me = await client.get(f"{get_app_settings().API_V1_STR}/users/me", headers=headers)
    assert me.status_code == 200 and me.json()["id"] == str(owner_id)
    denied = await client.post(
        f"{get_app_settings().API_V1_STR}/items/",
        headers=headers,
        json={"title": "Owned item"},
    )
    assert denied.status_code == 403

    edited = await client.patch(
        f"{URL}{key_id}",
        headers=superuser_token_headers,
        json={"name": "Edited", "role": "read_write"},
    )
    assert edited.status_code == 200 and edited.json()["name"] == "Edited"
    assert edited.json()["allowed_ips"] == "127.0.0.1/32"
    item_response = await client.post(
        f"{get_app_settings().API_V1_STR}/items/",
        headers=headers,
        json={"title": "Owned item"},
    )
    assert item_response.status_code == 200
    item_id = uuid.UUID(item_response.json()["id"])

    revoked = await client.delete(f"{URL}{key_id}", headers=superuser_token_headers)
    assert revoked.status_code == 200
    assert await db.get(ApiKey, key_id) is None
    await db.refresh(owner)
    assert not owner.is_active
    assert await db.get(Item, item_id) is not None
    assert (
        await client.get(f"{get_app_settings().API_V1_STR}/users/me", headers=headers)
    ).status_code == 401
    events = (
        await db.exec(
            select(AuditLog).where(
                col(AuditLog.action).in_(
                    ["create_api_key", "update_api_key", "revoke_api_key"]
                )
            )
        )
    ).all()
    assert len(events) == 3
    assert all(raw_key not in event.message for event in events)


async def test_revoke_removes_unused_service_account(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    created = (
        await client.post(URL, headers=superuser_token_headers, json={"name": "Unused"})
    ).json()
    key = await db.get(ApiKey, created["id"])
    assert key
    owner_id = key.user_id
    assert (
        await client.delete(f"{URL}{key.id}", headers=superuser_token_headers)
    ).status_code == 200
    assert await db.get(User, owner_id) is None


async def test_api_key_admin_permissions(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    for method, path, body in [
        ("GET", URL, None),
        ("POST", URL, {"name": "Denied"}),
        ("PATCH", f"{URL}1", {"name": "Denied"}),
        ("DELETE", f"{URL}1", None),
    ]:
        response = await client.request(
            method, path, headers=normal_user_token_headers, json=body
        )
        assert response.status_code == 403


async def test_api_key_validation_and_missing_keys(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    assert (
        await client.post(
            URL,
            headers=superuser_token_headers,
            json={"name": "Invalid", "allowed_ips": "not-an-ip"},
        )
    ).status_code == 422
    assert (
        await client.post(
            URL,
            headers=superuser_token_headers,
            json={"name": "Missing", "user_id": str(uuid.uuid4())},
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"{URL}99999", headers=superuser_token_headers, json={"name": "Missing"}
        )
    ).status_code == 404
    assert (
        await client.delete(f"{URL}99999", headers=superuser_token_headers)
    ).status_code == 404


async def test_expired_and_ip_restricted_keys(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    for extra, status in [
        ({"expires_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()}, 401),
        ({"allowed_ips": "192.0.2.0/24"}, 403),
    ]:
        response = await client.post(
            URL, headers=superuser_token_headers, json={"name": "Restricted", **extra}
        )
        assert response.status_code == 200
        me = await client.get(
            f"{get_app_settings().API_V1_STR}/users/me",
            headers={"X-API-Key": response.json()["key"]},
        )
        assert me.status_code == status


async def test_password_login_disabled_for_service_account(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    created = (
        await client.post(
            URL, headers=superuser_token_headers, json={"name": "Service"}
        )
    ).json()
    key = await db.get(ApiKey, created["id"])
    assert key
    owner = await db.get(User, key.user_id)
    assert owner
    assert (
        await auth_service.authenticate(
            session=db, email=owner.email, password="anything"
        )
        is None
    )

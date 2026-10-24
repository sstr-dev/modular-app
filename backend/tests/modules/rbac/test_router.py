from datetime import timedelta

import pytest
from httpx2 import AsyncClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.modules.auth.service import create_access_token
from app.modules.rbac.models import (
    Permission,
    Role,
    RolePermission,
    UserPermission,
    UserRole,
)
from app.modules.users.models import User
from tests.utils.utils import TEST_SUPERUSER_EMAIL

pytestmark = pytest.mark.anyio


@pytest.fixture
async def superuser_token_headers(db: AsyncSession) -> dict[str, str]:
    user = (await db.exec(select(User).where(User.email == TEST_SUPERUSER_EMAIL))).one()
    token = create_access_token(user.id, timedelta(minutes=5))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def normal_user_token_headers(db: AsyncSession) -> dict[str, str]:
    user = User(
        email="rbac-user@example.com", hashed_password="unused", is_superuser=False
    )
    db.add(user)
    await db.commit()
    token = create_access_token(user.id, timedelta(minutes=5))
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("resource", ["roles", "permissions"])
@pytest.mark.parametrize(
    ("method", "suffix"),
    [("get", "/"), ("post", "/"), ("get", "/1"), ("patch", "/1"), ("delete", "/1")],
)
async def test_rbac_requires_superuser(
    client: AsyncClient,
    normal_user_token_headers: dict[str, str],
    resource: str,
    method: str,
    suffix: str,
) -> None:
    url = f"{get_app_settings().API_V1_STR}/{resource}{suffix}"
    body = {"key": "restricted"}
    if resource == "roles":
        body["name"] = "Restricted"
    for headers, expected in [({}, 401), (normal_user_token_headers, 403)]:
        response = await client.request(method, url, headers=headers, json=body)
        assert response.status_code == expected


@pytest.mark.parametrize("resource", ["roles", "permissions"])
async def test_rbac_crud(
    client: AsyncClient, superuser_token_headers: dict[str, str], resource: str
) -> None:
    url = f"{get_app_settings().API_V1_STR}/{resource}/"
    headers = superuser_token_headers
    body = {"key": "manage", "description": "Initial description"}
    if resource == "roles":
        body["name"] = "Manage"
    response = await client.post(url, headers=headers, json=body)
    assert response.status_code == 201
    record = response.json()
    detail_url = f"{url}{record['id']}"
    assert record["key"] == "manage"
    assert "users" not in record
    assert record["is_system"] is False
    for value in [True, False, None]:
        response = await client.post(
            url, headers=headers, json={**body, "is_system": value}
        )
        assert response.status_code == 422
        response = await client.patch(
            detail_url, headers=headers, json={"is_system": value}
        )
        assert response.status_code == 422
    assert (await client.get(detail_url, headers=headers)).json() == record
    assert (await client.post(url, headers=headers, json=body)).status_code == 409

    listing = await client.get(url, headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {"data": [record], "count": 1}
    for query in ["skip=-1", "limit=0", "limit=201"]:
        assert (await client.get(f"{url}?{query}", headers=headers)).status_code == 422

    response = await client.patch(
        detail_url, headers=headers, json={"description": None}
    )
    assert response.status_code == 200
    assert response.json()["description"] is None
    assert response.json()["key"] == "manage"
    assert (
        await client.patch(detail_url, headers=headers, json={"key": None})
    ).status_code == 422

    second = await client.post(url, headers=headers, json={**body, "key": "other"})
    second_url = f"{url}{second.json()['id']}"
    assert (
        await client.patch(second_url, headers=headers, json={"key": "manage"})
    ).status_code == 409
    assert (await client.get(second_url, headers=headers)).json()["key"] == "other"
    assert (await client.delete(detail_url, headers=headers)).status_code == 200
    for method in ["get", "patch", "delete"]:
        response = await client.request(method, detail_url, headers=headers, json={})
        assert response.status_code == 404


async def test_rbac_delete_removes_links(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    user = (await db.exec(select(User).where(User.email == TEST_SUPERUSER_EMAIL))).one()
    role = Role(key="linked-role", name="Linked role")
    permission = Permission(key="linked-permission")
    db.add(role)
    db.add(permission)
    await db.commit()
    await db.refresh(role)
    await db.refresh(permission)
    db.add(UserRole(user_id=user.id, role_id=role.id))
    db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    await db.commit()

    for resource, identifier in [("roles", role.id), ("permissions", permission.id)]:
        response = await client.delete(
            f"{get_app_settings().API_V1_STR}/{resource}/{identifier}",
            headers=superuser_token_headers,
        )
        assert response.status_code == 200
    for model in [UserRole, UserPermission, RolePermission]:
        assert not (await db.exec(select(model))).all()

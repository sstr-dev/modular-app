import uuid
from unittest.mock import patch

import pytest
from httpx2 import AsyncClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.security import verify_password_async
from app.modules.notifications import config as notification_config
from app.modules.users import service as user_service
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from tests.modules.users.helpers import create_random_user
from tests.utils.utils import (
    TEST_PASSWORD,
    TEST_SUPERUSER_EMAIL,
    TEST_USER_EMAIL,
    random_email,
    random_lower_string,
)

pytestmark = pytest.mark.anyio


async def test_get_users_superuser_me(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/me", headers=superuser_token_headers
    )
    current_user = r.json()
    assert current_user
    assert current_user["is_active"] is True
    assert current_user["is_superuser"]
    assert current_user["email"] == TEST_SUPERUSER_EMAIL


async def test_get_users_normal_user_me(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/me", headers=normal_user_token_headers
    )
    current_user = r.json()
    assert current_user
    assert current_user["is_active"] is True
    assert current_user["is_superuser"] is False
    assert current_user["email"] == TEST_USER_EMAIL


async def test_create_user_new_email(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    with (
        patch("app.modules.notifications.service.send_email", return_value=None),
        patch.object(
            notification_config.get_settings(), "SMTP_HOST", "smtp.example.com"
        ),
        patch.object(
            notification_config.get_settings(), "SMTP_USER", "admin@example.com"
        ),
    ):
        username = random_email()
        password = random_lower_string()
        data = {"email": username, "password": password}
        r = await client.post(
            f"{get_app_settings().API_V1_STR}/users/",
            headers=superuser_token_headers,
            json=data,
        )
        assert 200 <= r.status_code < 300
        created_user = r.json()
        user = await user_service.get_user_by_email(session=db, email=username)
        assert user
        assert user.email == created_user["email"]


async def test_get_existing_user_as_superuser(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)
    user_id = user.id
    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/{user_id}",
        headers=superuser_token_headers,
    )
    assert 200 <= r.status_code < 300
    api_user = r.json()
    existing_user = await user_service.get_user_by_email(session=db, email=username)
    assert existing_user
    assert existing_user.email == api_user["email"]


async def test_get_non_existing_user_as_superuser(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 404
    assert r.json() == {"detail": "User not found"}


async def test_get_existing_user_current_user(
    client: AsyncClient, db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)
    user_id = user.id

    login_data = {
        "username": username,
        "password": password,
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    tokens = r.json()
    a_token = tokens["access_token"]
    headers = {"Authorization": f"Bearer {a_token}"}

    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/{user_id}",
        headers=headers,
    )
    assert 200 <= r.status_code < 300
    api_user = r.json()
    existing_user = await user_service.get_user_by_email(session=db, email=username)
    assert existing_user
    assert existing_user.email == api_user["email"]


async def test_get_existing_user_permissions_error(
    db: AsyncSession,
    client: AsyncClient,
    normal_user_token_headers: dict[str, str],
) -> None:
    user = await create_random_user(db)

    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/{user.id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "The user doesn't have enough privileges"}


async def test_get_non_existing_user_permissions_error(
    client: AsyncClient,
    normal_user_token_headers: dict[str, str],
) -> None:
    user_id = uuid.uuid4()

    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/{user_id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "The user doesn't have enough privileges"}


async def test_create_user_existing_username(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    # username = email
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    await user_service.create_user(session=db, user_create=user_in)
    data = {"email": username, "password": password}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/users/",
        headers=superuser_token_headers,
        json=data,
    )
    created_user = r.json()
    assert r.status_code == 400
    assert "_id" not in created_user


async def test_create_user_by_normal_user(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    username = random_email()
    password = random_lower_string()
    data = {"email": username, "password": password}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/users/",
        headers=normal_user_token_headers,
        json=data,
    )
    assert r.status_code == 403


async def test_retrieve_users(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    await user_service.create_user(session=db, user_create=user_in)

    username2 = random_email()
    password2 = random_lower_string()
    user_in2 = UserCreate(email=username2, password=password2)
    await user_service.create_user(session=db, user_create=user_in2)

    r = await client.get(
        f"{get_app_settings().API_V1_STR}/users/", headers=superuser_token_headers
    )
    all_users = r.json()

    assert len(all_users["data"]) > 1
    assert "count" in all_users
    for item in all_users["data"]:
        assert "email" in item


async def test_update_user_me(
    client: AsyncClient, normal_user_token_headers: dict[str, str], db: AsyncSession
) -> None:
    full_name = "Updated Name"
    email = random_email()
    data = {"full_name": full_name, "email": email}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me",
        headers=normal_user_token_headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()
    assert updated_user["email"] == email
    assert updated_user["full_name"] == full_name

    user_query = (
        select(User)
        .execution_options(populate_existing=True)
        .where(User.email == email)
    )
    user_db = (await db.exec(user_query)).first()
    assert user_db
    assert user_db.email == email
    assert user_db.full_name == full_name


async def test_update_password_me(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    assert TEST_PASSWORD is not None
    new_password = random_lower_string()
    data = {
        "current_password": TEST_PASSWORD,
        "new_password": new_password,
    }
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()
    assert updated_user["message"] == "Password updated successfully"

    user_query = (
        select(User)
        .execution_options(populate_existing=True)
        .where(User.email == TEST_SUPERUSER_EMAIL)
    )
    user_db = (await db.exec(user_query)).first()
    assert user_db
    assert user_db.email == TEST_SUPERUSER_EMAIL
    verified, _ = await verify_password_async(new_password, user_db.hashed_password)
    assert verified

    # Password changes revoke sessions; authenticate before reverting it.
    login = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token",
        data={"username": TEST_SUPERUSER_EMAIL, "password": new_password},
    )
    assert login.status_code == 200
    superuser_token_headers = {
        "Authorization": f"Bearer {login.json()['access_token']}"
    }
    old_data = {
        "current_password": new_password,
        "new_password": TEST_PASSWORD,
    }
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=old_data,
    )
    await db.refresh(user_db)

    assert r.status_code == 200
    verified, _ = await verify_password_async(TEST_PASSWORD, user_db.hashed_password)
    assert verified


async def test_update_password_me_incorrect_password(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    new_password = random_lower_string()
    data = {"current_password": new_password, "new_password": new_password}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 400
    updated_user = r.json()
    assert updated_user["detail"] == "Incorrect password"


async def test_update_user_me_email_exists(
    client: AsyncClient, normal_user_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)

    data = {"email": user.email}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me",
        headers=normal_user_token_headers,
        json=data,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "User with this email already exists"


async def test_update_password_me_same_password_error(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    assert TEST_PASSWORD is not None
    data = {
        "current_password": TEST_PASSWORD,
        "new_password": TEST_PASSWORD,
    }
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/me/password",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 400
    updated_user = r.json()
    assert (
        updated_user["detail"] == "New password cannot be the same as the current one"
    )


async def test_register_user(client: AsyncClient, db: AsyncSession) -> None:
    username = random_email()
    password = random_lower_string()
    full_name = random_lower_string()
    data = {"email": username, "password": password, "full_name": full_name}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/users/signup",
        json=data,
    )
    assert r.status_code == 200
    created_user = r.json()
    assert created_user["email"] == username
    assert created_user["full_name"] == full_name

    user_query = (
        select(User)
        .execution_options(populate_existing=True)
        .where(User.email == username)
    )
    user_db = (await db.exec(user_query)).first()
    assert user_db
    assert user_db.email == username
    assert user_db.full_name == full_name
    verified, _ = await verify_password_async(password, user_db.hashed_password)
    assert verified


async def test_register_user_already_exists_error(client: AsyncClient) -> None:
    password = random_lower_string()
    full_name = random_lower_string()
    data = {
        "email": TEST_SUPERUSER_EMAIL,
        "password": password,
        "full_name": full_name,
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/users/signup",
        json=data,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "The user with this email already exists in the system"


async def test_update_user(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)

    data = {"full_name": "Updated_full_name"}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/{user.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 200
    updated_user = r.json()

    assert updated_user["full_name"] == "Updated_full_name"

    user_query = (
        select(User)
        .execution_options(populate_existing=True)
        .where(User.email == username)
    )
    user_db = (await db.exec(user_query)).first()
    await db.refresh(user_db)
    assert user_db
    assert user_db.full_name == "Updated_full_name"


async def test_update_user_not_exists(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"full_name": "Updated_full_name"}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "The user with this id does not exist in the system"


async def test_update_user_email_exists(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)

    username2 = random_email()
    password2 = random_lower_string()
    user_in2 = UserCreate(email=username2, password=password2)
    user2 = await user_service.create_user(session=db, user_create=user_in2)

    data = {"email": user2.email}
    r = await client.patch(
        f"{get_app_settings().API_V1_STR}/users/{user.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "User with this email already exists"


async def test_delete_user_me(client: AsyncClient, db: AsyncSession) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)
    user_id = user.id

    login_data = {
        "username": username,
        "password": password,
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    tokens = r.json()
    a_token = tokens["access_token"]
    headers = {"Authorization": f"Bearer {a_token}"}

    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/me",
        headers=headers,
    )
    assert r.status_code == 200
    deleted_user = r.json()
    assert deleted_user["message"] == "User deleted successfully"
    result = (
        await db.exec(
            select(User)
            .execution_options(populate_existing=True)
            .where(User.id == user_id)
        )
    ).first()
    assert result is None

    user_query = (
        select(User).execution_options(populate_existing=True).where(User.id == user_id)
    )
    user_db = (await db.exec(user_query)).first()
    assert user_db is None


async def test_delete_user_me_as_superuser(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/me",
        headers=superuser_token_headers,
    )
    assert r.status_code == 403
    response = r.json()
    assert response["detail"] == "Super users are not allowed to delete themselves"


async def test_delete_user_super_user(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)
    user_id = user.id
    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/{user_id}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200
    deleted_user = r.json()
    assert deleted_user["message"] == "User deleted successfully"
    result = (
        await db.exec(
            select(User)
            .execution_options(populate_existing=True)
            .where(User.id == user_id)
        )
    ).first()
    assert result is None


async def test_delete_user_not_found(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"


async def test_delete_user_current_super_user_error(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    super_user = await user_service.get_user_by_email(
        session=db, email=TEST_SUPERUSER_EMAIL
    )
    assert super_user
    user_id = super_user.id

    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/{user_id}",
        headers=superuser_token_headers,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "Super users are not allowed to delete themselves"


async def test_delete_user_without_privileges(
    client: AsyncClient, normal_user_token_headers: dict[str, str], db: AsyncSession
) -> None:
    username = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=username, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)

    r = await client.delete(
        f"{get_app_settings().API_V1_STR}/users/{user.id}",
        headers=normal_user_token_headers,
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "The user doesn't have enough privileges"


async def test_user_list_includes_automatic_oidc_roles(
    client: AsyncClient, superuser_token_headers: dict[str, str], db: AsyncSession
) -> None:
    from app.modules.auth.models import OIDCRoleGrant, OIDCSettings
    from app.modules.rbac.models import Role, UserRole

    user = await create_random_user(db)
    other = await create_random_user(db)
    role = Role(key=random_lower_string(), name="Mapped role")
    provider = OIDCSettings(slug=random_lower_string(), enabled=True)
    db.add_all([role, provider])
    await db.flush()
    db.add_all(
        [
            UserRole(user_id=user.id, role_id=role.id),
            OIDCRoleGrant(user_id=user.id, role_id=role.id, provider_id=provider.id),
        ]
    )
    await db.commit()

    async def entry():
        response = await client.get(
            f"{get_app_settings().API_V1_STR}/users/",
            headers=superuser_token_headers,
        )
        assert response.status_code == 200
        entries = {item["id"]: item for item in response.json()["data"]}
        assert entries[str(other.id)]["oidc_roles"] == []
        return entries[str(user.id)]

    result = await entry()
    assert [item["id"] for item in result["roles"]] == [role.id]
    assert len(result["oidc_roles"]) == 1
    mapped = result["oidc_roles"][0]
    assert mapped["id"] == role.id
    assert mapped["provider_id"] == provider.id
    assert mapped["provider_slug"] == provider.slug
    assert mapped["provider_enabled"] is True

    provider.enabled = False
    db.add(provider)
    await db.commit()
    assert (await entry())["oidc_roles"][0]["provider_enabled"] is False

from unittest.mock import patch

import pytest
from httpx2 import AsyncClient
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.security import get_password_hash_async, verify_password_async
from app.modules.auth.service import generate_password_reset_token
from app.modules.notifications import config as notification_config
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from app.modules.users.service import create_user
from tests.modules.users.helpers import user_authentication_headers
from tests.utils.utils import (
    TEST_PASSWORD,
    TEST_SUPERUSER_EMAIL,
    random_email,
    random_lower_string,
)

pytestmark = pytest.mark.anyio


async def test_get_access_token(client: AsyncClient) -> None:
    assert TEST_PASSWORD is not None
    login_data = {
        "username": TEST_SUPERUSER_EMAIL,
        "password": TEST_PASSWORD,
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    tokens = r.json()
    assert r.status_code == 200
    assert "access_token" in tokens
    assert tokens["access_token"]


async def test_get_access_token_incorrect_password(client: AsyncClient) -> None:
    login_data = {
        "username": TEST_SUPERUSER_EMAIL,
        "password": "incorrect",
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    assert r.status_code == 400


async def test_use_access_token(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/test-token",
        headers=superuser_token_headers,
    )
    result = r.json()
    assert r.status_code == 200
    assert "email" in result


async def test_recovery_password(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    with (
        patch.object(
            notification_config.get_settings(), "SMTP_HOST", "smtp.example.com"
        ),
        patch.object(
            notification_config.get_settings(), "SMTP_USER", "admin@example.com"
        ),
    ):
        email = "test@example.com"
        r = await client.post(
            f"{get_app_settings().API_V1_STR}/password-recovery/{email}",
            headers=normal_user_token_headers,
        )
        assert r.status_code == 200
        assert r.json() == {
            "message": "If that email is registered, we sent a password recovery link"
        }


async def test_recovery_password_user_not_exits(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    email = "jVgQr@example.com"
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/password-recovery/{email}",
        headers=normal_user_token_headers,
    )
    # Should return 200 with generic message to prevent email enumeration attacks
    assert r.status_code == 200
    assert r.json() == {
        "message": "If that email is registered, we sent a password recovery link"
    }


async def test_reset_password(client: AsyncClient, db: AsyncSession) -> None:
    email = random_email()
    password = random_lower_string()
    new_password = random_lower_string()

    user_create = UserCreate(
        email=email,
        full_name="Test User",
        password=password,
        is_active=True,
        is_superuser=False,
    )
    user = await create_user(session=db, user_create=user_create)
    token = generate_password_reset_token(email=email)
    headers = await user_authentication_headers(
        client=client, email=email, password=password
    )
    data = {"new_password": new_password, "token": token}

    r = await client.post(
        f"{get_app_settings().API_V1_STR}/reset-password/",
        headers=headers,
        json=data,
    )

    assert r.status_code == 200
    assert r.json() == {"message": "Password updated successfully"}

    await db.refresh(user)
    verified, _ = await verify_password_async(new_password, user.hashed_password)
    assert verified


async def test_reset_password_invalid_token(
    client: AsyncClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"new_password": "changethis", "token": "invalid"}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/reset-password/",
        headers=superuser_token_headers,
        json=data,
    )
    response = r.json()

    assert "detail" in response
    assert r.status_code == 400
    assert response["detail"] == "Invalid token"


async def test_login_with_bcrypt_password_upgrades_to_argon2(
    client: AsyncClient, db: AsyncSession
) -> None:
    """Test that logging in with a bcrypt password hash upgrades it to argon2."""
    email = random_email()
    password = random_lower_string()

    # Create a bcrypt hash directly (simulating legacy password)
    bcrypt_hasher = BcryptHasher()
    bcrypt_hash = bcrypt_hasher.hash(password)
    assert bcrypt_hash.startswith("$2")  # bcrypt hashes start with $2

    user = User(email=email, hashed_password=bcrypt_hash, is_active=True)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    assert user.hashed_password.startswith("$2")

    login_data = {"username": email, "password": password}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    await db.refresh(user)

    # Verify the hash was upgraded to argon2
    assert user.hashed_password.startswith("$argon2")

    verified, updated_hash = await verify_password_async(password, user.hashed_password)
    assert verified
    # Should not need another update since it's already argon2
    assert updated_hash is None


async def test_login_with_argon2_password_keeps_hash(
    client: AsyncClient, db: AsyncSession
) -> None:
    """Test that logging in with an argon2 password hash does not update it."""
    email = random_email()
    password = random_lower_string()

    # Create an argon2 hash (current default)
    argon2_hash = await get_password_hash_async(password)
    assert argon2_hash.startswith("$argon2")

    # Create user with argon2 hash
    user = User(email=email, hashed_password=argon2_hash, is_active=True)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    original_hash = user.hashed_password

    login_data = {"username": email, "password": password}
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    await db.refresh(user)

    assert user.hashed_password == original_hash
    assert user.hashed_password.startswith("$argon2")

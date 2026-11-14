import pytest
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.security import verify_password_async
from app.modules.auth import service as auth_service
from app.modules.users import service as user_service
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from tests.utils.utils import random_email, random_lower_string

pytestmark = pytest.mark.anyio


async def test_authenticate_user(db: AsyncSession) -> None:
    email = random_email()
    password = random_lower_string()
    user_in = UserCreate(email=email, password=password)
    user = await user_service.create_user(session=db, user_create=user_in)
    authenticated_user = await auth_service.authenticate(
        session=db, email=email, password=password
    )
    assert authenticated_user
    assert user.email == authenticated_user.email


async def test_not_authenticate_user(db: AsyncSession) -> None:
    email = random_email()
    password = random_lower_string()
    user = await auth_service.authenticate(session=db, email=email, password=password)
    assert user is None


async def test_authenticate_user_with_bcrypt_upgrades_to_argon2(
    db: AsyncSession,
) -> None:
    """Test that a user with bcrypt password hash gets upgraded to argon2 on login."""
    email = random_email()
    password = random_lower_string()

    # Create a bcrypt hash directly (simulating legacy password)
    bcrypt_hasher = BcryptHasher()
    bcrypt_hash = bcrypt_hasher.hash(password)
    assert bcrypt_hash.startswith("$2")  # bcrypt hashes start with $2

    # Create user with bcrypt hash directly in the database
    user = User(email=email, hashed_password=bcrypt_hash)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Verify the hash is bcrypt before authentication
    assert user.hashed_password.startswith("$2")

    # Authenticate - this should upgrade the hash to argon2
    authenticated_user = await auth_service.authenticate(
        session=db, email=email, password=password
    )
    assert authenticated_user
    assert authenticated_user.email == email

    await db.refresh(authenticated_user)

    # Verify the hash was upgraded to argon2
    assert authenticated_user.hashed_password.startswith("$argon2")

    verified, updated_hash = await verify_password_async(
        password, authenticated_user.hashed_password
    )
    assert verified
    # Should not need another update since it's already argon2
    assert updated_hash is None


async def test_password_reset_token_round_trip():
    email = random_email()
    assert (
        auth_service.verify_password_reset_token(
            auth_service.generate_password_reset_token(email)
        )
        == email
    )


@pytest.mark.parametrize(
    "kind", ["expired", "wrong_key", "wrong_algorithm", "malformed"]
)
async def test_password_reset_rejects_invalid_tokens(kind):
    from datetime import UTC, datetime, timedelta

    import jwt

    from app.modules.auth.config import get_settings

    key = get_settings().SECRET_KEY.get_secret_value()
    claims = {
        "sub": "user@example.com",
        "exp": datetime.now(UTC) + timedelta(minutes=-1 if kind == "expired" else 1),
    }
    token = jwt.encode(
        claims,
        {"wrong_key": "w" * 64, "wrong_algorithm": key * 2}.get(kind, key),
        algorithm="HS384" if kind == "wrong_algorithm" else "HS256",
    )
    assert (
        auth_service.verify_password_reset_token(
            "not-a-token" if kind == "malformed" else token
        )
        is None
    )

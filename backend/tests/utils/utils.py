import random
import string

from httpx2 import AsyncClient

from app.core.config import get_app_settings

TEST_SUPERUSER_EMAIL = "admin@example.com"
TEST_USER_EMAIL = "test@example.com"
TEST_PASSWORD = "test-password-123"


def random_lower_string() -> str:
    return "".join(random.choices(string.ascii_lowercase, k=32))


def random_email() -> str:
    return f"{random_lower_string()}@{random_lower_string()}.com"


async def get_superuser_token_headers(client: AsyncClient) -> dict[str, str]:
    assert TEST_PASSWORD is not None
    login_data = {
        "username": TEST_SUPERUSER_EMAIL,
        "password": TEST_PASSWORD,
    }
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/login/access-token", data=login_data
    )
    tokens = r.json()
    a_token = tokens["access_token"]
    headers = {"Authorization": f"Bearer {a_token}"}
    return headers

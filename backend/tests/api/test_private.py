import uuid

import pytest
from httpx2 import AsyncClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.modules.users.models import User

pytestmark = pytest.mark.anyio


async def test_create_user(client: AsyncClient, db: AsyncSession) -> None:
    r = await client.post(
        f"{get_app_settings().API_V1_STR}/private/users/",
        json={
            "email": "pollo@listo.com",
            "password": "password123",
            "full_name": "Pollo Listo",
        },
    )

    assert r.status_code == 200

    data = r.json()

    user = (await db.exec(select(User).where(User.id == uuid.UUID(data["id"])))).first()

    assert user
    assert user.email == "pollo@listo.com"
    assert user.full_name == "Pollo Listo"

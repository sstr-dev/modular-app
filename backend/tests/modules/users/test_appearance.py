import pytest
from httpx2 import AsyncClient
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.modules.users.models import User
from tests.utils.utils import TEST_USER_EMAIL

pytestmark = pytest.mark.anyio

APPEARANCE = {"mode": "dark", "accent": "violet", "base": "slate", "radius": "large"}


def _url(path: str) -> str:
    return f"{get_app_settings().API_V1_STR}/users{path}"


async def test_appearance_is_null_until_saved(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = await client.get(_url("/me"), headers=normal_user_token_headers)
    assert r.status_code == 200
    assert r.json()["appearance"] is None


async def test_save_appearance_round_trip(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = await client.put(
        _url("/me/appearance"), headers=normal_user_token_headers, json=APPEARANCE
    )
    assert r.status_code == 200
    assert r.json() == APPEARANCE

    me = await client.get(_url("/me"), headers=normal_user_token_headers)
    assert me.json()["appearance"] == APPEARANCE


async def test_save_appearance_fills_defaults(
    client: AsyncClient, normal_user_token_headers: dict[str, str]
) -> None:
    r = await client.put(
        _url("/me/appearance"),
        headers=normal_user_token_headers,
        json={"accent": "rose"},
    )
    assert r.status_code == 200
    assert r.json() == {
        "mode": "system",
        "accent": "rose",
        "base": "neutral",
        "radius": "default",
    }


@pytest.mark.parametrize(
    "body",
    [{"accent": "plaid"}, {"mode": "sepia"}, {"radius": "huge"}, {"extra": 1}],
)
async def test_save_appearance_rejects_unknown_values(
    client: AsyncClient,
    normal_user_token_headers: dict[str, str],
    body: dict[str, object],
) -> None:
    r = await client.put(
        _url("/me/appearance"), headers=normal_user_token_headers, json=body
    )
    assert r.status_code == 422


async def test_save_appearance_requires_login(client: AsyncClient) -> None:
    r = await client.put(_url("/me/appearance"), json=APPEARANCE)
    assert r.status_code == 401


async def test_stale_stored_appearance_reads_as_null(
    client: AsyncClient, normal_user_token_headers: dict[str, str], db: AsyncSession
) -> None:
    """A value a later version dropped must not break reading the own user."""
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    user.appearance = {**APPEARANCE, "accent": "retired-colour"}
    db.add(user)
    await db.commit()

    r = await client.get(_url("/me"), headers=normal_user_token_headers)
    assert r.status_code == 200
    assert r.json()["appearance"] is None

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.modules.app_settings.models import AppSettings
from tests.utils.utils import TEST_PASSWORD, TEST_SUPERUSER_EMAIL, TEST_USER_EMAIL

pytestmark = pytest.mark.anyio
URL = "/api/v1/app-settings"


async def test_defaults_and_admin_permissions(
    client, db, normal_user_token_headers, superuser_token_headers
):
    response = await client.get(URL + "/public-info")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    defaults = response.json()
    assert defaults["auth_mode"] == "required"
    assert defaults["password_login_enabled"]
    assert defaults["registration_enabled"]
    assert await db.get(AppSettings, 1) is None
    assert (await client.get(URL)).status_code == 401
    assert (await client.put(URL, json={})).status_code == 401
    assert (await client.get(URL, headers=normal_user_token_headers)).status_code == 403
    assert (
        await client.put(URL, headers=normal_user_token_headers, json={})
    ).status_code == 403
    updated = {
        **defaults,
        "app_name": "Workshop",
        "auth_mode": "optional",
        "default_timezone": "Europe/Berlin",
    }
    assert (
        await client.put(URL, headers=superuser_token_headers, json=updated)
    ).status_code == 200
    assert (await client.get(URL + "/public-info")).json() == updated
    assert (await db.get(AppSettings, 1)).app_name == "Workshop"


@pytest.mark.parametrize(
    "body",
    [
        {"auth_mode": "open"},
        {"app_name": " "},
        {"default_timezone": "invalid"},
        {"default_language": "invalid language"},
        {"public_url": "javascript:alert(1)"},
        {"public_url": "https://user:secret@example.com"},
        {"public_url": "https://example.com/?token=secret"},
    ],
)
async def test_invalid_settings(client, superuser_token_headers, body):
    assert (
        await client.put(URL, headers=superuser_token_headers, json=body)
    ).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"auth_mode": "disabled"},
        {"password_login_enabled": False},
    ],
)
async def test_login_policy_keeps_admin_access(
    client, normal_user_token_headers, superuser_token_headers, body
):
    assert normal_user_token_headers
    assert (
        await client.put(URL, headers=superuser_token_headers, json=body)
    ).status_code == 200
    for email, status in [(TEST_USER_EMAIL, 403), (TEST_SUPERUSER_EMAIL, 200)]:
        response = await client.post(
            "/api/v1/login/access-token",
            data={"username": email, "password": TEST_PASSWORD},
        )
        assert response.status_code == status
    assert (await client.get("/api/v1/users/me")).status_code == 401
    assert (
        await client.post(
            "/api/v1/users/signup",
            json={"email": "new@example.com", "password": TEST_PASSWORD},
        )
    ).status_code == 403


async def test_registration_disabled_and_canonical_callback(
    client, superuser_token_headers
):
    response = await client.put(
        URL,
        headers=superuser_token_headers,
        json={"registration_enabled": False, "public_url": "https://app.example"},
    )
    assert response.status_code == 200
    assert (
        await client.post(
            "/api/v1/users/signup",
            json={"email": "new@example.com", "password": TEST_PASSWORD},
        )
    ).status_code == 403
    provider = await client.post(
        "/api/v1/oidc/providers",
        headers=superuser_token_headers,
        json={
            "slug": "authentik",
            "enabled": True,
            "issuer_url": "https://id.example",
            "client_id": "app",
        },
    )
    assert provider.status_code == 201
    assert (
        provider.json()["callback_url"]
        == "https://app.example/api/v1/oidc/authentik/callback"
    )
    assert (await client.get("/api/v1/oidc/public-info")).json()["enabled"]
    await client.put(
        URL, headers=superuser_token_headers, json={"auth_mode": "disabled"}
    )
    assert (await client.get("/api/v1/oidc/public-info")).json() == {
        "enabled": False,
        "providers": [],
    }


def test_singleton_constraint():
    engine = create_engine("sqlite://")
    AppSettings.__table__.create(engine)
    with Session(engine) as session:
        session.add(AppSettings(id=2))
        with pytest.raises(IntegrityError):
            session.commit()
    engine.dispose()

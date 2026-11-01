import pytest
from cryptography.fernet import Fernet
from sqlmodel import select

from app.core import encryption
from app.core.config import EncryptionSettings
from app.modules.auth.models import OIDCSettings
from app.modules.rbac.models import Permission, Role, UserPermission
from app.modules.users.models import User
from tests.utils.utils import TEST_USER_EMAIL

pytestmark = pytest.mark.anyio
URL = "/api/v1/oidc/settings"


async def test_secret_lifecycle_and_group_mapping(
    client, db, superuser_token_headers, monkeypatch
):
    keys = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=None, OIDC_ENC_KEY=Fernet.generate_key().decode()
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: keys)
    db.add(Role(key="oidc-reader", name="Reader"))
    await db.commit()
    headers = superuser_token_headers
    response = await client.get(URL, headers=headers)
    assert response.status_code == 200
    assert not response.json()["client_secret_set"]
    assert await db.get(OIDCSettings, 1) is None
    body = {
        "enabled": True,
        "issuer_url": "https://provider.example",
        "client_id": "app",
        "client_secret": "private-secret",
        "auto_create_users": True,
        "group_role_mapping": {"team": ["oidc-reader"]},
    }
    response = await client.put(URL, headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["client_secret_set"]
    assert "private-secret" not in response.text
    assert "client_secret_enc" not in response.text
    stored = await db.get(OIDCSettings, 1)
    assert stored.get_client_secret() == "private-secret"
    assert stored.group_role_mapping == {"team": ["oidc-reader"]}
    del body["client_secret"]
    assert (await client.put(URL, headers=headers, json=body)).status_code == 200
    await db.refresh(stored)
    assert stored.get_client_secret() == "private-secret"
    body["clear_client_secret"] = True
    assert not (await client.put(URL, headers=headers, json=body)).json()[
        "client_secret_set"
    ]
    await db.refresh(stored)
    assert stored.client_secret_enc is None


@pytest.mark.parametrize(
    "body",
    [
        {"enabled": True},
        {"issuer_url": "file:///etc/passwd"},
        {"scopes": "email"},
        {"group_role_mapping": {"team": ["missing"]}},
        {"client_secret": "secret", "clear_client_secret": True},
    ],
)
async def test_invalid_settings_do_not_persist(
    client, db, superuser_token_headers, body
):
    assert (
        await client.put(URL, headers=superuser_token_headers, json=body)
    ).status_code == 422
    assert await db.get(OIDCSettings, 1) is None


async def test_oidc_read_and_write_permissions(client, db, normal_user_token_headers):
    headers = normal_user_token_headers
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=headers)).status_code == 403
    assert (await client.put(URL, headers=headers, json={})).status_code == 403
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    read = Permission(key="oidc:read")
    write = Permission(key="oidc:write")
    db.add_all([read, write])
    await db.flush()
    db.add(UserPermission(user_id=user.id, permission_id=read.id))
    await db.commit()
    assert (await client.get(URL, headers=headers)).status_code == 200
    assert (await client.put(URL, headers=headers, json={})).status_code == 403
    assert (
        await client.get("/api/v1/oidc/providers", headers=headers)
    ).status_code == 200
    assert (
        await client.post("/api/v1/oidc/providers", headers=headers, json={})
    ).status_code == 403
    assert (
        await client.put("/api/v1/oidc/providers/1", headers=headers, json={})
    ).status_code == 403
    db.add(UserPermission(user_id=user.id, permission_id=write.id))
    await db.commit()
    assert (await client.put(URL, headers=headers, json={})).status_code == 200


async def test_missing_encryption_key_does_not_persist(
    client, db, superuser_token_headers, monkeypatch
):
    monkeypatch.setattr(
        encryption,
        "get_encryption_settings",
        lambda: EncryptionSettings(_env_file=None, DB_ENC_KEY=None, OIDC_ENC_KEY=None),
    )
    response = await client.put(
        URL, headers=superuser_token_headers, json={"client_secret": "secret"}
    )
    assert response.status_code == 503
    assert await db.get(OIDCSettings, 1) is None


async def test_public_login_settings_without_configuration(client, db):
    response = await client.get("/api/v1/oidc/public-info")
    assert response.status_code == 200
    assert response.json() == {"enabled": False, "providers": []}
    assert response.headers["cache-control"] == "no-store"
    assert await db.get(OIDCSettings, 1) is None
    assert (await client.get(URL)).status_code == 401


@pytest.mark.parametrize("enabled", [True, False])
async def test_public_login_settings_exclude_admin_configuration(client, db, enabled):
    db.add(
        OIDCSettings(
            enabled=enabled,
            slug="private",
            issuer_url="https://private-provider.example",
            client_id="private-client",
            client_secret_enc="encrypted-secret",
            button_text="Continue with Company SSO",
            auto_create_users=True,
            group_role_mapping={"internal-group": ["admin"]},
        )
    )
    await db.commit()
    response = await client.get("/api/v1/oidc/public-info")
    assert response.status_code == 200
    assert response.json() == {
        "enabled": enabled,
        "providers": (
            [
                {
                    "id": 1,
                    "button_text": "Continue with Company SSO",
                    "icon_url": None,
                    "login_url": "http://test/api/v1/oidc/private/start",
                }
            ]
            if enabled
            else []
        ),
    }
    assert (await client.put(URL, json={"enabled": False})).status_code == 401


async def test_discovery_and_provider_isolation(client, superuser_token_headers):
    headers = superuser_token_headers
    for provider_id in (1, 2):
        response = await client.put(
            f"{URL}?provider_id={provider_id}",
            headers=headers,
            json={
                "client_id": f"client-{provider_id}",
                "discovery_url": "https://id.example/custom/discovery",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == provider_id
        assert data["callback_url"].endswith(f"/api/v1/oidc/{data['slug']}/callback")
        assert data["discovery_url"] == "https://id.example/custom/discovery"
    response = await client.get(URL, headers=headers)
    assert response.json()["client_id"] == "client-1"
    response = await client.get(f"{URL}?provider_id=2", headers=headers)
    assert response.json()["client_id"] == "client-2"
    response = await client.put(f"{URL}?provider_id=2", headers=headers, json={})
    assert response.json()["discovery_url"] is None
    assert (
        await client.get(f"{URL}?provider_id=999", headers=headers)
    ).status_code == 404
    assert (
        await client.put(URL, headers=headers, json={"discovery_url": "invalid"})
    ).status_code == 422


async def test_public_info_lists_only_enabled_providers(
    client, superuser_token_headers
):
    for provider_id, enabled in [(3, True), (1, False), (2, True)]:
        response = await client.put(
            f"{URL}?provider_id={provider_id}",
            headers=superuser_token_headers,
            json={
                "enabled": enabled,
                "issuer_url": "https://private.example",
                "client_id": "private-client",
                "slug": f"provider-{provider_id}",
                "button_text": f"Provider {provider_id}",
                "icon_url": "https://assets.example/icon.png",
            },
        )
        assert response.status_code == 200
    response = await client.get("/api/v1/oidc/public-info")
    assert response.json() == {
        "enabled": True,
        "providers": [
            {
                "id": provider_id,
                "button_text": f"Provider {provider_id}",
                "icon_url": "https://assets.example/icon.png",
                "login_url": f"http://test/api/v1/oidc/provider-{provider_id}/start",
            }
            for provider_id in (2, 3)
        ],
    }
    assert response.headers["cache-control"] == "no-store"
    for icon_url in ["javascript:alert(1)", "data:image/svg+xml,test", "invalid"]:
        response = await client.put(
            URL, headers=superuser_token_headers, json={"icon_url": icon_url}
        )
        assert response.status_code == 422


async def test_provider_list_create_and_update(client, superuser_token_headers):
    url = "/api/v1/oidc/providers"
    headers = superuser_token_headers
    assert (await client.get(url)).status_code == 401
    assert (await client.post(url, json={})).status_code == 401
    response = await client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.json()["providers"] == []
    ids = []
    for label in ["Company", "Partner"]:
        response = await client.post(url, headers=headers, json={"button_text": label})
        assert response.status_code == 201
        ids.append(response.json()["id"])
        assert not response.json()["enabled"]
        assert response.json()["callback_url"].endswith(
            f"/{response.json()['slug']}/callback"
        )
    assert ids[0] != ids[1]
    response = await client.get(url, headers=headers)
    assert [p["button_text"] for p in response.json()["providers"]] == [
        "Company",
        "Partner",
    ]
    assert all("client_secret_enc" not in p for p in response.json()["providers"])
    response = await client.put(
        f"{url}/{ids[1]}", headers=headers, json={"button_text": "Updated"}
    )
    assert response.status_code == 200
    assert (await client.get(f"{url}/{ids[0]}", headers=headers)).json()[
        "button_text"
    ] == "Company"
    assert (await client.get(f"{url}/{ids[1]}", headers=headers)).json()[
        "button_text"
    ] == "Updated"
    assert (await client.get(f"{url}/999", headers=headers)).status_code == 404
    assert (await client.put(f"{url}/999", headers=headers, json={})).status_code == 404


async def test_provider_slug_unique_and_callback(client, superuser_token_headers):
    url = "/api/v1/oidc/providers"
    headers = superuser_token_headers
    response = await client.post(url, headers=headers, json={"slug": "authentik"})
    assert response.status_code == 201
    provider_id = response.json()["id"]
    assert response.json()["callback_url"].endswith("/oidc/authentik/callback")
    assert (
        await client.post(url, headers=headers, json={"slug": "authentik"})
    ).status_code == 409
    other = await client.post(url, headers=headers, json={"slug": "other"})
    assert (
        await client.put(
            f"{url}/{other.json()['id']}", headers=headers, json={"slug": "authentik"}
        )
    ).status_code == 409
    unchanged = await client.put(f"{url}/{provider_id}", headers=headers, json={})
    assert unchanged.json()["slug"] == "authentik"
    updated = await client.put(
        f"{url}/{provider_id}", headers=headers, json={"slug": "company-sso"}
    )
    assert updated.json()["callback_url"].endswith("/oidc/company-sso/callback")
    listing = (await client.get(url, headers=headers)).json()
    assert (
        listing["callback_url_template"].replace("{slug}", "company-sso")
        == updated.json()["callback_url"]
    )
    for slug in ["", "Auth", "a/b", "a?b", "a b", "-auth", "auth-", "a" * 101]:
        assert (
            await client.post(url, headers=headers, json={"slug": slug})
        ).status_code == 422

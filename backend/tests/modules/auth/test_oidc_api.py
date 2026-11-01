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

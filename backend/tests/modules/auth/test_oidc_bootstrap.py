import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core import encryption
from app.core.config import EncryptionSettings
from app.modules.auth.bootstrap import initialize_oidc
from app.modules.auth.config import OIDCBootstrapSettings
from app.modules.auth.models import OIDCSettings


@pytest.mark.anyio
async def test_oidc_env_seed_preserves_saved_settings(db, monkeypatch):
    keys = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=None, OIDC_ENC_KEY=Fernet.generate_key().decode()
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: keys)
    for key, value in {
        "OIDC_ENABLED": "true",
        "OIDC_ISSUER_URL": "https://provider.example/realm",
        "OIDC_CLIENT_ID": "app",
        "OIDC_CLIENT_SECRET": "secret",
        "OIDC_AUTO_CREATE_USERS": "true",
        "OIDC_GROUPS_CLAIM": "team_groups",
        "OIDC_GROUP_ROLE_MAPPING": '{"team":["reader","operator"]}',
    }.items():
        monkeypatch.setenv(key, value)
    settings = OIDCBootstrapSettings(_env_file=None)
    await initialize_oidc(db, settings)
    stored = await db.get(OIDCSettings, 1)
    assert stored.enabled and stored.auto_create_users
    assert stored.groups_claim == "team_groups"
    assert stored.group_role_mapping == {"team": ["reader", "operator"]}
    assert stored.client_secret_enc != "secret"
    assert stored.get_client_secret() == "secret"
    stored.auto_create_users = False
    stored.group_role_mapping = {}
    await db.commit()
    await initialize_oidc(db, settings)
    await db.refresh(stored)
    assert not stored.auto_create_users
    assert stored.group_role_mapping == {}


@pytest.mark.anyio
async def test_no_oidc_env_does_not_create_settings(db, monkeypatch):
    for key in OIDCBootstrapSettings.model_fields:
        monkeypatch.delenv(key, raising=False)
    settings = OIDCBootstrapSettings(_env_file=None)
    assert not settings.OIDC_AUTO_CREATE_USERS
    await initialize_oidc(db, settings)
    assert await db.get(OIDCSettings, 1) is None


@pytest.mark.parametrize(
    "values",
    [
        {"OIDC_ENABLED": True},
        {"OIDC_ISSUER_URL": "not-a-url"},
        {"OIDC_GROUP_ROLE_MAPPING": {"team": "admin"}},
        {"OIDC_GROUP_ROLE_MAPPING": {"": ["reader"]}},
        {"OIDC_GROUP_ROLE_MAPPING": {"team": [""]}},
    ],
)
def test_invalid_oidc_env_is_rejected(values):
    with pytest.raises(ValidationError):
        OIDCBootstrapSettings(_env_file=None, **values)

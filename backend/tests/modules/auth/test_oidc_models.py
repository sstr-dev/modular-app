import pytest
from cryptography.fernet import Fernet
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.core import encryption
from app.core.config import EncryptionSettings
from app.modules.auth.models import OIDCAuthState, OIDCSettings


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    OIDCSettings.__table__.create(engine)
    OIDCAuthState.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_settings_encrypt_and_persist_secret(session, monkeypatch):
    keys = EncryptionSettings(
        _env_file=None,
        DB_ENC_KEY=None,
        OIDC_ENC_KEY=Fernet.generate_key().decode("ascii"),
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: keys)
    settings = OIDCSettings()
    settings.set_client_secret("oidc-client-secret")
    session.add(settings)
    session.commit()
    session.expire_all()
    stored = session.get(OIDCSettings, 1)
    assert stored.client_secret_enc != "oidc-client-secret"
    assert stored.get_client_secret() == "oidc-client-secret"
    assert "client_secret_enc" not in stored.model_dump()
    assert not stored.enabled
    assert stored.scopes == "openid email profile"
    previous_update = stored.updated_at
    stored.set_client_secret(None)
    session.commit()
    session.refresh(stored)
    assert stored.get_client_secret() is None
    assert stored.updated_at >= previous_update


def test_settings_allow_multiple_providers(session):
    first, second = OIDCSettings(), OIDCSettings()
    session.add_all([first, second])
    session.commit()
    assert first.id != second.id


def test_auth_state_is_unique_and_can_be_consumed(session):
    values = {
        "state": "state",
        "code_verifier": "verifier",
        "nonce": "nonce",
        "redirect_uri": "/dashboard",
    }
    state = OIDCAuthState(**values)
    session.add(state)
    session.commit()
    session.refresh(state)
    assert state.used_at is None
    assert "code_verifier" not in state.model_dump()
    state.used_at = state.created_at
    session.commit()
    session.refresh(state)
    assert state.used_at == state.created_at
    session.add(OIDCAuthState(**values))
    with pytest.raises(IntegrityError):
        session.commit()

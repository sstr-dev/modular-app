"""OIDC provider settings and single-use authorization state."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Column, DateTime, Text
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.encryption import decrypt_oidc_secret, encrypt_oidc_secret
from app.core.models import ORMModel


class OIDCSettings(ORMModel, table=True):
    __tablename__ = "oidc_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_oidc_settings_singleton"),)

    id: int = Field(default=1, primary_key=True)
    enabled: bool = False
    issuer_url: str | None = Field(default=None, max_length=500)
    client_id: str | None = Field(default=None, max_length=255)
    client_secret_enc: str | None = Field(
        default=None, sa_column=Column(Text), exclude=True, repr=False
    )
    scopes: str = Field(default="openid email profile", max_length=500)
    button_text: str = Field(default="Login with SSO", max_length=100)
    auto_create_users: bool = False
    groups_claim: str = Field(default="groups", max_length=255)
    group_role_mapping: dict[str, list[str]] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(
            DateTime(timezone=True), nullable=False, onupdate=get_datetime_utc
        ),
    )

    def set_client_secret(self, value: str | None) -> None:
        self.client_secret_enc = None if value is None else encrypt_oidc_secret(value)

    def get_client_secret(self) -> str | None:
        if self.client_secret_enc is None:
            return None
        return decrypt_oidc_secret(self.client_secret_enc)


class OIDCAuthState(ORMModel, table=True):
    __tablename__ = "oidc_auth_states"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    state: str = Field(max_length=128, unique=True, index=True)
    code_verifier: str = Field(max_length=128, exclude=True, repr=False)
    nonce: str = Field(max_length=128)
    redirect_uri: str = Field(max_length=500)
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    used_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )

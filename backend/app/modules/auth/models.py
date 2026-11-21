"""OIDC provider settings and single-use authorization state."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Column, DateTime, Text, UniqueConstraint
from sqlmodel import Field, Relationship

from app.core.datetime import get_datetime_utc
from app.core.encryption import decrypt_oidc_secret, encrypt_oidc_secret
from app.core.models import ORMModel


class OIDCSettings(ORMModel, table=True):
    __tablename__ = "oidc_settings"

    id: int | None = Field(default=None, primary_key=True)
    slug: str = Field(
        default_factory=lambda: f"provider-{uuid.uuid4().hex}",
        max_length=100,
        unique=True,
        index=True,
    )
    enabled: bool = False
    discovery_url: str | None = Field(default=None, max_length=500)
    issuer_url: str | None = Field(default=None, max_length=500)
    client_id: str | None = Field(default=None, max_length=255)
    client_secret_enc: str | None = Field(
        default=None, sa_column=Column(Text), exclude=True, repr=False
    )
    scopes: str = Field(default="openid email profile", max_length=500)
    icon_url: str | None = Field(default=None, max_length=500)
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
    provider_id: int | None = Field(
        default=None, foreign_key="oidc_settings.id", ondelete="CASCADE", index=True
    )
    link_session_id: uuid.UUID | None = Field(
        default=None, foreign_key="user_session.id", ondelete="CASCADE"
    )
    link_claims: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON(none_as_null=True), nullable=True),
        exclude=True,
        repr=False,
    )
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


if TYPE_CHECKING:
    from app.modules.users.models import User


class OAuthIdentity(ORMModel, table=True):
    """An OIDC subject belongs to exactly one issuer and local user."""

    __tablename__ = "oauth_identity"
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_oauth_identity_issuer_subject"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    issuer: str = Field(max_length=500)
    subject: str = Field(max_length=255)
    provider_email: str | None = Field(default=None, max_length=255)
    provider_email_verified: bool = False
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
    last_used_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    user: User = Relationship(back_populates="oauth_identities")


class UserSession(ORMModel, table=True):
    """Revocable application session; never store the bearer token itself."""

    __tablename__ = "user_session"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    oauth_identity_id: uuid.UUID | None = Field(
        default=None, foreign_key="oauth_identity.id", ondelete="SET NULL", index=True
    )
    token_hash: str = Field(max_length=64, unique=True, exclude=True, repr=False)
    # After a refresh the previous token stays valid until previous_valid_until,
    # so requests already sent with it (other tabs, parallel calls) succeed.
    previous_token_hash: str | None = Field(
        default=None, max_length=64, index=True, exclude=True, repr=False
    )
    previous_valid_until: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True)), exclude=True
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    last_used_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True)
    )
    revoked_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    user_agent: str | None = Field(default=None, max_length=500)
    ip_address: str | None = Field(default=None, max_length=50)
    name: str | None = Field(default=None, max_length=100)
    user: User = Relationship(back_populates="sessions")


class OIDCLoginTicket(ORMModel, table=True):
    """Short-lived, browser-bound handoff; contains no application bearer token."""

    __tablename__ = "oidc_login_ticket"
    code_hash: str = Field(primary_key=True, max_length=64)
    browser_hash: str = Field(max_length=64, exclude=True, repr=False)
    provider_id: int = Field(foreign_key="oidc_settings.id", ondelete="CASCADE")
    identity_id: uuid.UUID = Field(foreign_key="oauth_identity.id", ondelete="CASCADE")
    expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False, index=True)
    )
    used_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )


class OIDCRoleGrant(ORMModel, table=True):
    """Provider-owned role assignments; independent of administrator assignments."""

    __tablename__ = "oidc_role_grant"
    provider_id: int = Field(
        foreign_key="oidc_settings.id", ondelete="CASCADE", primary_key=True
    )
    user_id: uuid.UUID = Field(
        foreign_key="user.id", ondelete="CASCADE", primary_key=True
    )
    role_id: int = Field(foreign_key="roles.id", ondelete="CASCADE", primary_key=True)

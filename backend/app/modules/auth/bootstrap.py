"""Seed OIDC settings from ENV without overwriting administrative changes."""

from sqlalchemy.exc import IntegrityError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.auth.config import OIDCBootstrapSettings
from app.modules.auth.models import OIDCSettings


async def initialize_oidc(
    session: AsyncSession, settings: OIDCBootstrapSettings
) -> None:
    if not settings.model_fields_set or await session.get(OIDCSettings, 1) is not None:
        return
    provider = OIDCSettings(
        id=1,
        slug=settings.OIDC_SLUG,
        discovery_url=str(settings.OIDC_DISCOVERY_URL)
        if settings.OIDC_DISCOVERY_URL
        else None,
        enabled=settings.OIDC_ENABLED,
        issuer_url=str(settings.OIDC_ISSUER_URL) if settings.OIDC_ISSUER_URL else None,
        client_id=settings.OIDC_CLIENT_ID,
        scopes=settings.OIDC_SCOPES,
        button_text=settings.OIDC_BUTTON_TEXT,
        auto_create_users=settings.OIDC_AUTO_CREATE_USERS,
        groups_claim=settings.OIDC_GROUPS_CLAIM,
        group_role_mapping=settings.OIDC_GROUP_ROLE_MAPPING,
    )
    if settings.OIDC_CLIENT_SECRET is not None:
        provider.set_client_secret(settings.OIDC_CLIENT_SECRET.get_secret_value())
    session.add(provider)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if await session.get(OIDCSettings, 1) is None:
            raise

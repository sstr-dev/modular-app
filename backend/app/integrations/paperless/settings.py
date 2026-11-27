"""Paperless-ngx connection on the settings page (env variables win)."""

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.paperless.config import get_settings
from app.integrations.settings import TokenConnection, require_token
from app.modules.app_settings import sections


class PaperlessConfig(TokenConnection):
    pass


async def _test(config: PaperlessConfig, _user: str) -> str:
    from app.integrations.paperless.api import client_for  # noqa: PLC0415

    paperless = client_for(config)
    if paperless is None:
        raise DomainError(status_code=409, detail="Paperless is not configured")
    count = await paperless.count()
    return f"Connected to Paperless-ngx ({count} documents)"


PAPERLESS = sections.register(
    sections.Section(
        key="paperless",
        label="Paperless-ngx",
        description="Attach documents from Paperless-ngx to assets, contracts "
        "and services; they stay in Paperless (no copy).",
        model=PaperlessConfig,
        env=get_settings,
        env_names={
            "url": "PAPERLESS_URL",
            "public_url": "PAPERLESS_PUBLIC_URL",
            "token": "PAPERLESS_TOKEN",
            "timeout_seconds": "PAPERLESS_TIMEOUT_SECONDS",
        },
        order=40,
        check=require_token("Paperless"),
        test=_test,
    )
)


async def paperless_config(session: AsyncSession | None = None) -> PaperlessConfig:
    return await sections.resolve(PAPERLESS, session)

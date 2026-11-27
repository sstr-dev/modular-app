"""NetBox connection on the settings page (env variables win)."""

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.netbox.config import get_settings
from app.integrations.settings import TokenConnection, require_token
from app.modules.app_settings import sections


class NetBoxConfig(TokenConnection):
    pass


async def _test(config: NetBoxConfig, _user: str) -> str:
    from app.integrations.netbox.api import client_for  # noqa: PLC0415

    netbox = client_for(config)
    if netbox is None:
        raise DomainError(status_code=409, detail="NetBox is not configured")
    version = await netbox.version()
    return "Connected to NetBox" + (f" {version}" if version else "")


NETBOX = sections.register(
    sections.Section(
        key="netbox",
        label="NetBox",
        description="Link assets to NetBox devices and virtual machines "
        "(read-only; NetBox stays the source for cabling and IPAM).",
        model=NetBoxConfig,
        env=get_settings,
        env_names={
            "url": "NETBOX_URL",
            "public_url": "NETBOX_PUBLIC_URL",
            "token": "NETBOX_TOKEN",
            "timeout_seconds": "NETBOX_TIMEOUT_SECONDS",
        },
        order=45,
        check=require_token("NetBox"),
        test=_test,
    )
)


async def netbox_config(session: AsyncSession | None = None) -> NetBoxConfig:
    return await sections.resolve(NETBOX, session)

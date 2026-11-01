from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.modules.app_settings.models import AppSettings


async def read_settings(session: AsyncSession) -> AppSettings:
    return await session.get(AppSettings, 1) or AppSettings(
        app_name=get_app_settings().PROJECT_NAME
    )


def registration_allowed(settings: AppSettings) -> bool:
    return (
        settings.registration_enabled
        and settings.password_login_enabled
        and settings.auth_mode != "disabled"
    )

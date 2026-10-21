"""Create the initial administrator without modifying existing accounts."""

import asyncio
from pathlib import Path

from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.users import service
from app.modules.users.config import BootstrapSettings
from app.modules.users.schemas import UserCreate


def _read_password(path: Path) -> str:
    with path.open(encoding="utf-8") as source:
        return source.read(131).removesuffix("\n").removesuffix("\r")


async def initialize_user(session: AsyncSession, settings: BootstrapSettings) -> None:
    existing = await service.get_user_by_email(
        session=session, email=settings.FIRST_SUPERUSER
    )
    if existing is not None:
        return

    password = (
        settings.FIRST_SUPERUSER_PASSWORD.get_secret_value()
        if settings.FIRST_SUPERUSER_PASSWORD is not None
        else None
    )
    if settings.FIRST_SUPERUSER_PASSWORD_FILE is not None:
        password = await asyncio.to_thread(
            _read_password, settings.FIRST_SUPERUSER_PASSWORD_FILE
        )
    if not password or not 8 <= len(password) <= 128 or password == "changethis":
        raise ValueError(
            "FIRST_SUPERUSER_PASSWORD or FIRST_SUPERUSER_PASSWORD_FILE must supply "
            "a non-default password between 8 and 128 characters"
        )

    await service.create_user(
        session=session,
        user_create=UserCreate(
            email=settings.FIRST_SUPERUSER,
            password=password,
            full_name=settings.FIRST_SUPERUSER_DISPLAY_NAME,
            is_superuser=True,
        ),
    )

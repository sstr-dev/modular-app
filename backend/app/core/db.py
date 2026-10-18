from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app import crud
from app.core.config import settings
from app.models import User, UserCreate


def create_db_engine(database_url: str) -> AsyncEngine:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite" and url.database not in (
        None,
        "",
        ":memory:",
    ):
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    db_engine = create_async_engine(
        url, pool_pre_ping=True, echo=settings.SQLALCHEMY_ECHO
    )
    if url.get_backend_name() == "sqlite":
        event.listen(db_engine.sync_engine, "connect", _configure_sqlite)
    return db_engine


def _configure_sqlite(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


engine = create_db_engine(settings.DATABASE_URL)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db(session: AsyncSession) -> None:
    # Tables should be created with Alembic migrations
    # But if you don't want to use migrations, create
    # the tables un-commenting the next lines
    # from sqlmodel import SQLModel

    # This works because the models are already imported and registered from app.models
    # SQLModel.metadata.create_all(engine)

    user = (
        await session.exec(select(User).where(User.email == settings.FIRST_SUPERUSER))
    ).first()
    if not user:
        # resolv password
        first_user_password = None
        if settings.FIRST_SUPERUSER_PASSWORD is not None:
            first_user_password = settings.FIRST_SUPERUSER_PASSWORD.get_secret_value()
        if settings.FIRST_SUPERUSER_PASSWORD_FILE:
            try:
                with settings.FIRST_SUPERUSER_PASSWORD_FILE.open(
                    encoding="utf-8"
                ) as source:
                    first_user_password = (
                        source.read(131).removesuffix("\n").removesuffix("\r")
                    )
            except OSError, UnicodeError:
                raise

        if first_user_password:
            # FIRST_SUPERUSER_USERNAME: str = "admin"

            user_in = UserCreate(
                full_name=settings.FIRST_SUPERUSER_DISPLAY_NAME,
                email=settings.FIRST_SUPERUSER,
                password=first_user_password,
                is_superuser=True,
            )
            user = await crud.create_user(session=session, user_create=user_in)
            if user is None:
                raise RuntimeError("Initial superuser was not created")
        else:
            raise ValueError(
                "Cannot create initial superuser: FIRST_SUPERUSER_PASSWORD or "
                "FIRST_SUPERUSER_PASSWORD_FILE must provide a non-empty password"
            )

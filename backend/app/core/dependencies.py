"""The application lifespan owns request.app.state.module_session_factory."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel.ext.asyncio.session import AsyncSession


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.module_session_factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]

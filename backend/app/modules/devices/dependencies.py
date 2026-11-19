"""`Authorization: Device <token>` for device endpoints."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.core.dependencies import SessionDep
from app.modules.devices import service
from app.modules.devices.models import Device

SCHEME = "Device"


async def get_current_device(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Device:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != SCHEME or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Device token required",
            headers={"WWW-Authenticate": SCHEME},
        )
    return await service.authenticate(session, token.strip())


CurrentDevice = Annotated[Device, Depends(get_current_device)]

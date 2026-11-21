from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import get_app_settings
from app.modules.auth.dependencies import CurrentUser

router = APIRouter(prefix="/utils", tags=["utils"])


class VersionInfo(BaseModel):
    version: str
    revision: str | None = None


@router.get("/health-check/", summary="Check application health")
async def health_check() -> bool:
    """Report application liveness without checking external services."""
    return True


@router.get("/version", response_model=VersionInfo, summary="Read the running version")
async def read_version(_user: CurrentUser) -> dict[str, str | None]:
    """Version and source revision of the running build (`dev` outside images)."""
    settings = get_app_settings()
    return {"version": settings.APP_VERSION, "revision": settings.APP_REVISION}

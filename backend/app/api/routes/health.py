from fastapi import APIRouter

router = APIRouter(prefix="/utils", tags=["utils"])


@router.get("/health-check/", summary="Check application health")
async def health_check() -> bool:
    """Report application liveness without checking external services."""
    return True

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic.networks import EmailStr

from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.notifications import service

router = APIRouter(prefix="/utils", tags=["utils"])


@router.post(
    "/test-email/",
    dependencies=[Depends(get_current_active_superuser)],
    status_code=201,
    summary="Test email",
    description="Send a test email to the specified address. Requires an active superuser.",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid operation"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Resource not found"},
        409: {"model": ErrorResponse, "description": "Conflicting data"},
        503: {"model": ErrorResponse, "description": "Required service unavailable"},
    },
    response_model=Message,
)
async def test_email(email_to: EmailStr) -> Any:
    """
    Send a test email to the specified address. Requires an active superuser.
    """
    try:
        return await service.handle_test_email(email_to=email_to)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

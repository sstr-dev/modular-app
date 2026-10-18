from fastapi import APIRouter, Depends
from pydantic.networks import EmailStr
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_active_superuser
from app.models import Message
from app.utils import generate_test_email, send_email

router = APIRouter(prefix="/utils", tags=["utils"])


@router.post(
    "/test-email/",
    dependencies=[Depends(get_current_active_superuser)],
    status_code=201,
)
async def test_email(email_to: EmailStr) -> Message:
    """
    Send a test email to the specified address. Requires an active superuser.
    """
    email_data = generate_test_email(email_to=email_to)
    await run_in_threadpool(
        send_email,
        email_to=email_to,
        subject=email_data.subject,
        html_content=email_data.html_content,
    )
    return Message(message="Test email sent")


@router.get("/health-check/", summary="Check application health")
async def health_check() -> bool:
    """Return true when the application can respond to HTTP requests.

    No authentication is required. This liveness check does not verify database,
    email, or other external service availability.
    """
    return True

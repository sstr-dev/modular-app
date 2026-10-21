"""Explicit email task registration for a separately configured Celery worker.

No automatic retries: SMTP acceptance can be ambiguous after connection loss.
The caller owns authorization and must publish only after required data commits.
"""

from celery import Celery, Task

from app.modules.notifications import service
from app.modules.notifications.schemas import EmailPayload


def register_tasks(celery_app: Celery) -> Task:

    @celery_app.task(name="app.notifications.send_email", shared=False)
    def send_email(*, email_to: str, subject: str = "", html_content: str = "") -> None:
        payload = EmailPayload(
            email_to=email_to, subject=subject, html_content=html_content
        )
        service.send_email(**payload.model_dump())

    return send_email

"""Explicit email task registration for a separately configured Celery worker.

No automatic retries: SMTP acceptance can be ambiguous after connection loss.
The caller owns authorization and must publish only after required data commits.
"""

import asyncio

from celery import Celery, Task

from app.core.config import get_database_settings
from app.core.database import database_scope
from app.modules.notifications import service
from app.modules.notifications.schemas import EmailPayload
from app.modules.notifications.settings import MailConfig, mail_config


async def _mail_config() -> MailConfig:
    """Settings saved on the settings page; workers have no app lifespan."""
    async with database_scope(get_database_settings()) as sessions:
        async with sessions() as session:
            return await mail_config(session)


def register_tasks(celery_app: Celery) -> Task:

    @celery_app.task(name="app.notifications.send_email", shared=False)
    def send_email(*, email_to: str, subject: str = "", html_content: str = "") -> None:
        payload = EmailPayload(
            email_to=email_to, subject=subject, html_content=html_content
        )
        service.send_email(**payload.model_dump(), config=asyncio.run(_mail_config()))

    return send_email

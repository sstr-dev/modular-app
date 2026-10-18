"""Explicit Celery construction; importing this module opens no connections."""

import asyncio
from uuid import UUID

from celery import Celery
from kombu.exceptions import OperationalError

from app.config.settings import Settings
from app.modules.tasks.domain import DispatchError, TaskPayload, task_type


def create_celery(settings: Settings) -> Celery:
    """Configure JSON-only transport and bounded broker publishing waits."""
    application = Celery(
        "modular_app",
        broker=settings.celery_broker_url,
        backend=settings.celery_result_backend,
        set_as_current=False,
    )
    application.conf.update(
        task_serializer="json",
        task_routes=settings.task_routes,
        result_serializer="json",
        accept_content=["json"],
        task_track_started=True,
        result_expires=86400,
        timezone="UTC",
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=3,
        broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 3},
        task_publish_retry=False,
        worker_prefetch_multiplier=1,
        worker_hijack_root_logger=False,
    )
    return application


class CeleryDispatcher:
    """Move Celery's synchronous publishing off the API event loop."""

    def __init__(self, application: Celery) -> None:
        self.application = application

    async def dispatch(self, task_id: UUID, payload: TaskPayload) -> None:
        """Use one stable identifier in the application DB and Celery."""
        try:
            await asyncio.to_thread(
                self.application.send_task,
                task_type(payload).value,
                kwargs={"task_id": str(task_id), "payload": payload.model_dump()},
                task_id=str(task_id),
            )
        except (OperationalError, OSError) as error:
            raise DispatchError(task_id) from error

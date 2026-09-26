"""Task submission scope shared by synchronous adapters and other workers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.config.settings import Settings
from app.core.events.transport import ValkeyEvents
from app.modules.tasks.service import TaskService
from app.modules.tasks.tracking import create_tracking
from app.tasks.celery_app import CeleryDispatcher, create_celery


@asynccontextmanager
async def task_service_scope(settings: Settings) -> AsyncIterator[TaskService]:
    """Own all resources inside the caller's loop and close them after submission."""
    database = create_tracking(settings)
    celery = create_celery(settings)
    events = ValkeyEvents(settings.events_url) if settings.events_enabled else None
    try:
        yield TaskService(database, CeleryDispatcher(celery), events)
    finally:
        try:
            await database.close()
        finally:
            try:
                if events:
                    await events.close()
            finally:
                celery.close()

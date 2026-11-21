import asyncio

from celery import Celery, Task
from celery.exceptions import Ignore

from app.core.config import get_database_settings
from app.core.database import database_scope
from app.modules.jobs import scheduler, service
from app.modules.jobs.models import Job


def register_tasks(application: Celery) -> Task:
    @application.task(
        name=service.TASK_NAME,
        shared=False,
        bind=True,
        acks_late=True,
        max_retries=None,
    )
    def run(self: Task, job_id: str) -> None:
        async def execute() -> tuple[float | None, str | None]:
            async with database_scope(get_database_settings()) as sessions:
                async with sessions() as session:
                    delay = await service.execute(session, job_id)
                    job = await session.get(Job, job_id, populate_existing=True)
                    return delay, job.status if job else None

        delay, status = asyncio.run(execute())
        if delay is not None:
            # SQL attempt limits are authoritative, also after manual dispatch.
            raise self.retry(countdown=delay, max_retries=None)
        if status == "failed":
            raise RuntimeError("Job handler failed")
        if status != "succeeded":
            raise Ignore()

    @application.task(
        name=scheduler.TICK_TASK,
        shared=False,
        ignore_result=True,
        monitoring_disabled=True,
    )
    def scheduler_tick() -> None:
        async def tick() -> None:
            async with database_scope(get_database_settings()) as sessions:
                async with sessions() as session:
                    await scheduler.tick(session)

        asyncio.run(tick())

    return run

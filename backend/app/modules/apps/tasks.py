"""Celery adapter; domain state wins over duplicate deliveries and telemetry."""

import asyncio
from asyncio import to_thread
from time import time

from celery import Celery, Task
from celery.exceptions import Ignore, Retry

from app.core.config import get_database_settings
from app.core.database import database_scope
from app.modules.apps import resilience, service
from app.modules.apps.models import ApplicationJob
from app.modules.workers import store

TASK_NAME = "app.apps.run_job"


def register_tasks(celery_app: Celery) -> Task:
    @celery_app.task(
        name=TASK_NAME, shared=False, acks_late=True, monitoring_managed=True, bind=True
    )
    def run_application_job(self: Task, job_id: str) -> None:
        async def progress(percent: int) -> bool:
            await to_thread(
                store.task_change, job_id, TASK_NAME, "active", progress=percent
            )
            return not await to_thread(store.is_cancel_requested, job_id)

        async def execute() -> str | None:
            async with database_scope(get_database_settings()) as sessions:
                async with sessions() as session:
                    await service.run_job(
                        session, job_id, progress, retry_attempt=self.request.retries
                    )
                    job = await session.get(ApplicationJob, job_id)
                    return job.status if job else None

        try:
            status = asyncio.run(execute())
        except service.AppJobCancelled:
            store.task_change(job_id, TASK_NAME, "cancelled")
            raise Ignore() from None
        except resilience.RetryableCheck as exc:
            store.task_change(
                job_id,
                TASK_NAME,
                "retrying",
                error=str(exc),
                retry_at=time() + exc.delay,
                attempt=self.request.retries,
            )
            try:
                raise self.retry(
                    exc=exc,
                    countdown=exc.delay,
                    max_retries=resilience.get_settings().APP_CHECK_MAX_RETRIES,
                )
            except Retry:
                raise
            except Exception:
                # Keep SQL queued and allow the existing Retry dispatch control.
                store.task_change(
                    job_id,
                    TASK_NAME,
                    "retrying",
                    error="Retry dispatch failed; retry from application jobs",
                    retry_at=None,
                )
                raise Ignore() from None
        except Exception as exc:
            store.task_change(job_id, TASK_NAME, "failed", error=resilience.reason(exc))
            raise
        if status == "succeeded":
            store.task_change(job_id, TASK_NAME, "succeeded")
        elif status == "failed":
            store.task_change(job_id, TASK_NAME, "failed")
        else:
            # Duplicate delivery must not report success for another execution.
            raise Ignore()

    return run_application_job

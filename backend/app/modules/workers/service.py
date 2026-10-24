"""Worker registry queries and domain-aware cancellation without a new SQL log."""

import logging
from asyncio import to_thread
from time import time

from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.apps import service as apps_service
from app.modules.apps.models import ApplicationJob
from app.modules.workers import store
from app.modules.workers.schemas import (
    TaskState,
    WorkerPublic,
    WorkersPublic,
    WorkerTask,
    WorkerTasksPublic,
)
from app.workers.config import get_settings


def read_workers() -> WorkersPublic:
    try:
        workers = [
            WorkerPublic.model_validate(record) for record in store.read_workers()
        ]
    except RedisError as exc:
        raise DomainError(
            status_code=503, detail="Worker registry unavailable"
        ) from exc
    return WorkersPublic(
        observed_at=time(),
        workers=workers,
        events_url=f"{get_app_settings().API_V1_STR}/workers/events",
        retention_seconds=get_settings().WORKER_RETENTION_SECONDS,
    )


def read_tasks(skip: int, limit: int, state: TaskState | None) -> WorkerTasksPublic:
    try:
        workers = {worker["id"]: worker for worker in store.read_workers()}
        tasks = [WorkerTask.model_validate(record) for record in store.read_tasks()]
    except RedisError as exc:
        raise DomainError(status_code=503, detail="Task tracking unavailable") from exc
    for task in tasks:
        if task.state in {"active", "reserved", "scheduled"} and task.worker_id:
            worker = workers.get(task.worker_id)
            if worker is None or worker["state"] == "offline":
                # An expired lease is not evidence that execution failed.
                task.state = "unknown"
    if state:
        tasks = [task for task in tasks if task.state == state]
    return WorkerTasksPublic(
        data=tasks[skip : skip + limit],
        count=len(tasks),
        retention_seconds=get_settings().WORKER_TASK_RETENTION_SECONDS,
    )


def read_task(task_id: str) -> WorkerTask:
    try:
        record = store.read_task(task_id)
        if record is None:
            raise DomainError(
                status_code=404, detail="Task tracking record expired or missing"
            )
        task = WorkerTask.model_validate(record)
        if task.state in {"active", "reserved", "scheduled"} and task.worker_id:
            workers = {worker["id"]: worker for worker in store.read_workers()}
            worker = workers.get(task.worker_id)
            if worker is None or worker["state"] == "offline":
                task.state = "unknown"
        return task
    except RedisError as exc:
        raise DomainError(status_code=503, detail="Task tracking unavailable") from exc


async def revoke_task(
    session: AsyncSession,
    worker: str | None,
    task_id: str,
    *,
    actor: str = "system",
    client_ip: str = "",
) -> str:
    from app.modules.apps.tasks import TASK_NAME
    from app.workers.celery_app import celery_app

    try:
        record = await to_thread(store.read_task, task_id)
        if not record:
            raise DomainError(
                status_code=404, detail="Task tracking record expired or missing"
            )
        task = WorkerTask.model_validate(record)
        if worker and task.worker_name and task.worker_name != worker:
            raise DomainError(
                status_code=409, detail="Task moved to a different worker"
            )
        if task.state in store.TERMINAL:
            raise DomainError(status_code=409, detail="Task already finished")
        if task.name == TASK_NAME:
            # Competes with the worker's queued -> running claim; never unlock running work.
            result = await session.exec(
                update(ApplicationJob)
                .where(
                    col(ApplicationJob.task_id) == task_id,
                    col(ApplicationJob.status) == "queued",
                )
                .values(
                    status="failed",
                    active_application_id=None,
                    finished_at=time(),
                    error="Cancelled by administrator",
                )
                .returning(
                    col(ApplicationJob.id),
                    col(ApplicationJob.archive_name),
                    col(ApplicationJob.operation),
                    col(ApplicationJob.application_id),
                )
            )
            job = result.first()
            if job is not None:
                apps_service.stage_audit(
                    session,
                    f"apps.{job.operation}.cancelled",
                    job.application_id,
                    actor=actor,
                    client_ip=client_ip,
                    job_id=job.id,
                    severity="WARNING",
                )
                await commit(session)
                await to_thread(store.task_change, task_id, task.name, "cancelled")
                if job.archive_name:
                    try:
                        await to_thread(
                            apps_service.archive_path(job.archive_name).unlink,
                            missing_ok=True,
                        )
                    except OSError:
                        logging.getLogger(__name__).warning(
                            "Cancelled job archive cleanup failed"
                        )
                return "Application job cancelled; the worker will skip it"
            await session.rollback()
            job = await session.get(ApplicationJob, task_id)
            if job is None or job.status != "running":
                raise DomainError(
                    status_code=409, detail="Application job already finished"
                )
            apps_service.stage_audit(
                session,
                "apps.cancel.requested",
                job.application_id,
                actor=actor,
                client_ip=client_ip,
                job_id=job.id,
            )
            await commit(session)
            if not await to_thread(store.request_cancel, task_id):
                raise DomainError(status_code=409, detail="Task already finished")
            return (
                "Cancellation requested; running work stops at the next safe checkpoint"
            )
        if task.state == "active":
            raise DomainError(
                status_code=409,
                detail="This task does not support cooperative cancellation",
            )
        await to_thread(celery_app.control.revoke, task_id, terminate=False)
        await to_thread(store.request_cancel, task_id)
        return "Revocation requested; a task that has already started will continue"
    except (RedisError, OperationalError, OSError, TimeoutError) as exc:
        raise DomainError(
            status_code=503, detail="Task control unavailable; refresh before retrying"
        ) from exc

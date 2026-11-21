import asyncio
import json
from time import time
from typing import Any

from pydantic import ValidationError
from sqlalchemy import update
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.jobs import (
    cleanup,  # noqa: F401 -- registers maintenance handler
    webhooks,  # noqa: F401 -- registers built-in handlers
)
from app.modules.jobs.models import EventRule, Job
from app.modules.jobs.registry import JobContext, RetryableJobError, handlers
from app.modules.jobs.schemas import JobInput, RuleInput

TASK_NAME = "app.jobs.run"


def validate_payload(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    handler = handlers.get(name)
    if handler is None:
        raise DomainError(status_code=422, detail="Unknown job handler")
    try:
        config = handler.config_schema.model_validate(payload.get("config", {}))
        result = {**payload, "config": config.model_dump(mode="json")}
        encoded = json.dumps(result, allow_nan=False)
        if len(encoded.encode()) > 65536:
            raise ValueError()
        loaded: dict[str, Any] = json.loads(encoded)
        return loaded
    except (ValidationError, ValueError, TypeError) as exc:
        raise DomainError(
            status_code=422, detail="Invalid job payload (maximum 64 KiB)"
        ) from exc


async def create_job(session: AsyncSession, body: JobInput, actor: str | None) -> Job:
    job = Job(
        handler=body.handler,
        payload=validate_payload(body.handler, body.payload),
        max_attempts=body.max_attempts,
        actor=actor,
    )
    session.add(job)
    await commit(session)
    return job


async def get_job(session: AsyncSession, job_id: str) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise DomainError(status_code=404, detail="Job not found")
    return job


async def dispatch(session: AsyncSession, job: Job) -> Job:
    if job.status not in {"queued", "retrying"}:
        raise DomainError(status_code=409, detail="Only pending jobs can be dispatched")
    from app.workers.celery_app import celery_app

    try:
        await asyncio.to_thread(
            celery_app.send_task,
            TASK_NAME,
            args=[job.id],
            task_id=job.id,
            countdown=max(0, (job.retry_at or 0) - time()),
        )
    except Exception:
        job.error = "Queue dispatch failed; dispatch this pending job again"
        session.add(job)
        await commit(session)
    return job


async def save_rule(
    session: AsyncSession,
    body: RuleInput,
    events: tuple[str, ...],
    rule_id: str | None = None,
) -> EventRule:
    if body.event not in events:
        raise DomainError(status_code=422, detail="Event is not bound to job rules")
    config = validate_payload(body.handler, {"config": body.config})["config"]
    try:
        if len(json.dumps(body.conditions, allow_nan=False).encode()) > 65536:
            raise ValueError()
    except (ValueError, TypeError) as exc:
        raise DomainError(status_code=422, detail="Invalid rule conditions") from exc
    values = {**body.model_dump(), "config": config}
    if rule_id:
        rule = await session.get(EventRule, rule_id)
        if rule is None:
            raise DomainError(status_code=404, detail="Rule not found")
        for key, value in values.items():
            setattr(rule, key, value)
    else:
        rule = EventRule(**values)
    session.add(rule)
    await commit(session)
    return rule


async def execute(session: AsyncSession, job_id: str) -> float | None:
    now = time()
    # Atomic claim: duplicate deliveries must never execute the same attempt.
    claimed = await session.exec(
        update(Job)
        .where(
            col(Job.id) == job_id,
            col(Job.status).in_(["queued", "retrying"]),
            (col(Job.retry_at).is_(None) | (col(Job.retry_at) <= now)),
            col(Job.attempts) < col(Job.max_attempts),
        )
        .values(
            status="running",
            attempts=Job.attempts + 1,
            started_at=now,
            retry_at=None,
            error=None,
        )
        .returning(col(Job.id))
    )
    found = claimed.scalar_one_or_none()
    await commit(session)
    if found is None:
        pending = await session.get(Job, job_id, populate_existing=True)
        if pending and pending.status == "retrying" and pending.retry_at:
            return max(0, pending.retry_at - time())
        return None
    job = await get_job(session, job_id)
    await session.refresh(job)
    delay = None
    try:
        handler = handlers[job.handler]
        result = await handler.execute(
            job.payload, JobContext(job.id, job.attempts, job.actor)
        )
        if result is not None:
            encoded = json.dumps(result, allow_nan=False)
            if not isinstance(result, dict) or len(encoded.encode()) > 65536:
                raise ValueError("Invalid job result")
            job.result = json.loads(encoded)
        job.status = "succeeded"
    except RetryableJobError:
        job.error = "Transient handler failure"
        if job.attempts < job.max_attempts:
            delay = min(300, 10 * 2 ** (job.attempts - 1))
            job.status = "retrying"
            job.retry_at = time() + delay
        else:
            job.status = "failed"
    except Exception:
        job.status = "failed"
        job.error = "Job handler failed"
    if job.status in {"succeeded", "failed"}:
        job.finished_at = time()
    session.add(job)
    await commit(session)
    return delay

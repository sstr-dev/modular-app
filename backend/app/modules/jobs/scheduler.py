"""DB-owned recurring schedules; beat supplies only the regular tick."""

from time import time

from sqlalchemy import update
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.jobs import service
from app.modules.jobs.models import Job, JobSchedule
from app.modules.jobs.schemas import ScheduleInput, SchedulePublic, ScheduleUpdate

TICK_TASK = "app.jobs.scheduler_tick"


async def save(
    session: AsyncSession, body: ScheduleInput, schedule_id: str | None = None
) -> JobSchedule:
    values = body.model_dump(exclude={"revision"})
    values["payload"] = service.validate_payload(body.handler, body.payload)
    if schedule_id:
        if not isinstance(body, ScheduleUpdate):
            raise DomainError(status_code=422, detail="Revision required")
        result = await session.exec(
            update(JobSchedule)
            .where(
                JobSchedule.id == schedule_id,
                JobSchedule.revision == body.revision,
            )
            .values(**values, revision=JobSchedule.revision + 1)
            .returning(JobSchedule.id)
        )
        if result.scalar_one_or_none() is None:
            await session.rollback()
            raise DomainError(
                status_code=409,
                detail="Schedule changed or removed; reload before saving",
            )
        await commit(session)
        return await session.get(JobSchedule, schedule_id, populate_existing=True)
    schedule = JobSchedule(**values)
    session.add(schedule)
    await commit(session)
    return schedule


async def tick(session: AsyncSession) -> None:
    now = time()
    due = (
        await session.exec(
            select(JobSchedule)
            .where(
                JobSchedule.enabled.is_(True),
                JobSchedule.next_run_at <= now,
            )
            .order_by(JobSchedule.next_run_at, JobSchedule.id)
            .limit(100)
        )
    ).all()
    due = [SchedulePublic.model_validate(row) for row in due]
    # Release the read transaction before claiming individual schedules.
    await session.commit()
    for schedule in due:
        claim = await session.exec(
            update(JobSchedule)
            .where(
                JobSchedule.id == schedule.id,
                JobSchedule.enabled.is_(True),
                JobSchedule.revision == schedule.revision,
                JobSchedule.next_run_at == schedule.next_run_at,
            )
            .values(
                next_run_at=now + schedule.interval_seconds,
                revision=JobSchedule.revision + 1,
            )
            .returning(JobSchedule.id)
        )
        if claim.scalar_one_or_none() is None:
            await session.rollback()
            continue
        active = (
            await session.exec(
                select(Job.id)
                .where(
                    Job.schedule_id == schedule.id,
                    Job.status.in_(["queued", "running", "retrying"]),
                )
                .limit(1)
            )
        ).first()
        if not active:
            job = Job(
                handler=schedule.handler,
                payload=schedule.payload,
                max_attempts=schedule.max_attempts,
                schedule_id=schedule.id,
                actor=f"schedule:{schedule.id}",
            )
            session.add(job)
            await session.exec(
                update(JobSchedule)
                .where(JobSchedule.id == schedule.id)
                .values(last_job_id=job.id)
            )
        # New job and next due time are committed together, before broker I/O.
        await commit(session)
    # Recover committed jobs even if the process/broker failed during publication.
    jobs = (
        await session.exec(
            select(Job)
            .where(
                Job.schedule_id.is_not(None),
                Job.status.in_(["queued", "retrying"]),
                (Job.retry_at.is_(None) | (Job.retry_at <= now)),
            )
            .order_by(Job.created_at, Job.id)
            .limit(100)
        )
    ).all()
    await session.commit()
    for job in jobs:
        try:
            await service.dispatch(session, job)
        except DomainError:
            await session.rollback()

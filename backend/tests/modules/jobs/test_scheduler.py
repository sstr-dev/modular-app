import asyncio
from time import time
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.modules.jobs import cleanup, scheduler, service
from app.modules.jobs.models import Job, JobSchedule
from app.modules.jobs.schemas import ScheduleInput, ScheduleUpdate

pytestmark = pytest.mark.anyio


def body(**values):
    return ScheduleInput(
        name="Cleanup",
        handler="maintenance.cleanup",
        payload={"config": {}},
        next_run_at=time() - 86400,
        **values,
    )


async def test_tick_atomic_no_overlap_and_recovers_dispatch(db, monkeypatch):
    dispatch = AsyncMock()
    monkeypatch.setattr(service, "dispatch", dispatch)
    schedule = await scheduler.save(db, body())
    await scheduler.tick(db)
    await db.refresh(schedule)
    assert schedule.next_run_at > time()
    jobs = (await db.exec(select(Job))).all()
    assert len(jobs) == 1
    assert schedule.last_job_id == jobs[0].id
    assert jobs[0].schedule_id == schedule.id
    dispatch.assert_awaited_once()
    # Recover a committed but unpublished job without creating another.
    await scheduler.tick(db)
    assert dispatch.await_count == 2
    schedule.next_run_at = time() - 1
    await db.commit()
    await scheduler.tick(db)
    assert len((await db.exec(select(Job))).all()) == 1
    jobs[0].status = "succeeded"
    jobs[0].finished_at = time()
    schedule.next_run_at = time() - 1
    await db.commit()
    await scheduler.tick(db)
    assert len((await db.exec(select(Job))).all()) == 2


async def test_concurrent_ticks_only_create_one_job(db, db_engine, monkeypatch):
    monkeypatch.setattr(service, "dispatch", AsyncMock())
    await scheduler.save(db, body())
    await scheduler.save(db, body())
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def tick():
        async with sessions() as session:
            await scheduler.tick(session)

    await asyncio.gather(tick(), tick())
    jobs = (await db.exec(select(Job))).all()
    assert len(jobs) == 2
    assert len({job.schedule_id for job in jobs}) == 2


async def test_disabled_and_revision_conflict(db, monkeypatch):
    monkeypatch.setattr(service, "dispatch", AsyncMock())
    schedule = await scheduler.save(db, body(enabled=False))
    await scheduler.tick(db)
    assert not (await db.exec(select(Job))).all()
    update = ScheduleUpdate(**body().model_dump(), revision=schedule.revision)
    await scheduler.save(db, update, schedule.id)
    with pytest.raises(DomainError) as exc:
        await scheduler.save(db, update, schedule.id)
    assert exc.value.status_code == 409


async def test_claim_and_job_creation_rollback_together(db, monkeypatch):
    schedule = await scheduler.save(db, body())
    schedule_id = schedule.id
    original_due = schedule.next_run_at
    real_add = db.add

    def fail(instance, **kwargs):
        if isinstance(instance, Job):
            raise RuntimeError("interrupted")
        return real_add(instance, **kwargs)

    monkeypatch.setattr(db, "add", fail)
    with pytest.raises(RuntimeError):
        await scheduler.tick(db)
    await db.rollback()
    recovered = await db.get(JobSchedule, schedule_id)
    assert recovered.next_run_at == original_due
    assert not (await db.exec(select(Job))).all()


async def test_cleanup_retention_and_bounded_batches(db):
    now = time()
    records = []
    for status, days in [
        ("succeeded", 31),
        ("failed", 91),
        ("failed", 31),
        ("succeeded", 1),
        ("running", 100),
        ("queued", 100),
        ("retrying", 100),
    ]:
        record = Job(handler="webhook", status=status, finished_at=now - days * 86400)
        db.add(record)
        records.append(record)
    await db.commit()
    expired_ids = {records[0].id, records[1].id}
    result = await cleanup.clean(db, cleanup.CleanupConfig(batch_size=1), "current-job")
    assert result == {"deleted_jobs": 1, "batch_limit_reached": True}
    result = await cleanup.clean(db, cleanup.CleanupConfig(), "current-job")
    assert result == {"deleted_jobs": 1, "batch_limit_reached": False}
    remaining = (await db.exec(select(Job))).all()
    assert len(remaining) == 5
    assert not expired_ids.intersection({job.id for job in remaining})


async def test_schedule_api(client, superuser_token_headers, normal_user_token_headers):
    base = "/api/v1/jobs/schedules"
    assert (
        await client.get(base, headers=normal_user_token_headers)
    ).status_code == 403
    headers = superuser_token_headers
    response = await client.post(base, json=body().model_dump(), headers=headers)
    assert response.status_code == 201, response.text
    schedule = response.json()
    response = await client.put(
        base + "/" + schedule["id"],
        json={
            **body(enabled=False).model_dump(),
            "revision": schedule["revision"],
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert len((await client.get(base, headers=headers)).json()) == 1
    assert (
        await client.delete(base + "/" + schedule["id"], headers=headers)
    ).status_code == 200
    assert (await client.get(base, headers=headers)).json() == []
    assert (
        await client.post(
            base, json={**body().model_dump(), "interval_seconds": 0}, headers=headers
        )
    ).status_code == 422


async def test_cleanup_handler_result_is_persisted(db_engine, db, monkeypatch):
    from contextlib import asynccontextmanager

    from app.modules.jobs.schemas import JobInput

    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )

    @asynccontextmanager
    async def scope(_settings):
        yield sessions

    monkeypatch.setattr(cleanup, "database_scope", scope)
    job = await service.create_job(db, JobInput(handler="maintenance.cleanup"), "admin")
    await service.execute(db, job.id)
    await db.refresh(job)
    assert job.status == "succeeded"
    assert job.result == {"deleted_jobs": 0, "batch_limit_reached": False}


async def test_beat_registration():
    from app.workers.celery_app import celery_app

    assert scheduler.TICK_TASK in celery_app.tasks
    entry = celery_app.conf.beat_schedule["job-schedules"]
    assert entry["task"] == scheduler.TICK_TASK
    assert entry["schedule"] == 30.0

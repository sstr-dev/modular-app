"""Bounded deletion of expired terminal job records, never active work."""

from time import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_database_settings
from app.core.database import commit, database_scope
from app.modules.jobs.models import Job
from app.modules.jobs.registry import Handler, JobContext, register


class CleanupConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    succeeded_days: int = Field(default=30, ge=1, le=3650)
    failed_days: int = Field(default=90, ge=1, le=3650)
    batch_size: int = Field(default=1000, ge=1, le=10000)


async def clean(
    session: AsyncSession, config: CleanupConfig, job_id: str
) -> dict[str, Any]:
    now = time()
    expired = or_(
        (col(Job.status) == "succeeded")
        & (col(Job.finished_at) < now - config.succeeded_days * 86400),
        (col(Job.status) == "failed")
        & (col(Job.finished_at) < now - config.failed_days * 86400),
    )
    ids = (
        await session.exec(
            select(Job.id)
            .where(expired, col(Job.id) != job_id)
            .order_by(col(Job.finished_at), col(Job.id))
            .limit(config.batch_size)
        )
    ).all()
    deleted = await session.exec(
        delete(Job).where(col(Job.id).in_(ids), expired).returning(col(Job.id))
    )
    count = len(deleted.scalars().all())
    await commit(session)
    return {"deleted_jobs": count, "batch_limit_reached": count == config.batch_size}


async def run(payload: dict[str, Any], context: JobContext) -> dict[str, Any]:
    config = CleanupConfig.model_validate(payload.get("config", {}))
    async with database_scope(get_database_settings()) as sessions:
        async with sessions() as session:
            return await clean(session, config, context.id)


register("maintenance.cleanup", Handler(run, CleanupConfig))

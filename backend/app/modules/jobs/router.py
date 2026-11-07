from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlmodel import select

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.jobs import scheduler, service
from app.modules.jobs.models import EventRule, Job, JobSchedule
from app.modules.jobs.registry import handlers
from app.modules.jobs.schemas import (
    JobInput,
    JobPublic,
    RuleInput,
    RulePublic,
    ScheduleInput,
    SchedulePublic,
    ScheduleUpdate,
)
from app.modules.users.models import User

Admin = Annotated[User, Depends(get_current_active_superuser)]
router = APIRouter(
    prefix="/jobs",
    tags=["jobs"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Superuser required"},
        404: {"model": ErrorResponse, "description": "Job or rule not found"},
        409: {"model": ErrorResponse, "description": "Job is not pending"},
    },
)


@router.get("/handlers", response_model=list[str])
async def list_handlers() -> list[str]:
    """List registered handler names. Handlers must also exist in the worker."""
    return sorted(handlers)


@router.get("/events", response_model=list[str])
async def list_events(request: Request) -> list[str]:
    """List events explicitly bound to persistent job rules in this API process."""
    return list(request.app.state.job_rules.events)


@router.get("/rules", response_model=list[RulePublic])
async def list_rules(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """List rules including configuration; restricted to superusers."""
    return (
        await session.exec(
            select(EventRule).order_by(EventRule.id).offset(skip).limit(limit)
        )
    ).all()


@router.post("/rules", response_model=RulePublic, status_code=201)
async def create_rule(body: RuleInput, session: SessionDep, request: Request):
    """Create a rule. Conditions are exact top-level payload field matches (AND)."""
    try:
        rule = await service.save_rule(
            session, body, request.app.state.job_rules.events
        )
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    request.app.state.job_rules.invalidate()
    return rule


@router.put("/rules/{rule_id}", response_model=RulePublic)
async def update_rule(
    rule_id: str, body: RuleInput, session: SessionDep, request: Request
):
    """Replace or disable a rule. Already queued jobs retain their configuration."""
    try:
        rule = await service.save_rule(
            session, body, request.app.state.job_rules.events, rule_id
        )
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    request.app.state.job_rules.invalidate()
    return rule


@router.delete("/rules/{rule_id}", response_model=Message)
async def delete_rule(rule_id: str, session: SessionDep, request: Request):
    """Delete a rule; existing jobs remain available."""
    rule = await session.get(EventRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Rule not found")
    await session.delete(rule)
    await commit(session)
    request.app.state.job_rules.invalidate()
    return Message(message="Rule deleted")


@router.get("/", response_model=list[JobPublic])
async def list_jobs(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """List persistent job status and attempts, newest first; payloads are omitted."""
    return (
        await session.exec(
            select(Job)
            .order_by(Job.created_at.desc(), Job.id)
            .offset(skip)
            .limit(limit)
        )
    ).all()


@router.post("/", response_model=JobPublic, status_code=201)
async def create_job(body: JobInput, session: SessionDep, admin: Admin):
    """Persist and dispatch a job. Broker failures leave it queued with an error."""
    try:
        job = await service.create_job(session, body, str(admin.id))
        return await service.dispatch(session, job)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.get("/schedules", response_model=list[SchedulePublic])
async def list_schedules(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """List recurring schedules; execution requires one beat process and a worker."""
    return (
        await session.exec(
            select(JobSchedule)
            .order_by(JobSchedule.name, JobSchedule.id)
            .offset(skip)
            .limit(limit)
        )
    ).all()


@router.post("/schedules", response_model=SchedulePublic, status_code=201)
async def create_schedule(body: ScheduleInput, session: SessionDep):
    """Create an interval schedule. Missed runs coalesce; active jobs never overlap."""
    try:
        return await scheduler.save(session, body)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.put("/schedules/{schedule_id}", response_model=SchedulePublic)
async def update_schedule(schedule_id: str, body: ScheduleUpdate, session: SessionDep):
    """Replace or pause a schedule using its revision. Existing jobs remain intact."""
    try:
        return await scheduler.save(session, body, schedule_id)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.delete("/schedules/{schedule_id}", response_model=Message)
async def delete_schedule(schedule_id: str, session: SessionDep):
    """Remove future scheduling; already created jobs are retained and executed."""
    schedule = await session.get(JobSchedule, schedule_id)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    await session.delete(schedule)
    await commit(session)
    return Message(message="Schedule deleted")


@router.get("/{job_id}", response_model=JobPublic)
async def read_job(job_id: str, session: SessionDep):
    """Read durable status; handler exception details and payloads are not exposed."""
    try:
        return await service.get_job(session, job_id)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("/{job_id}/dispatch", response_model=JobPublic)
async def dispatch_job(job_id: str, session: SessionDep):
    """Redispatch a pending job after broker failure, preserving attempt limits."""
    try:
        return await service.dispatch(session, await service.get_job(session, job_id))
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc

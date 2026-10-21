from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException
from sqlmodel import col, func, or_, select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.models import AuditLog, LogPublic, LogsPublic

router = APIRouter(prefix="/logs", tags=["logs"])


def _fmt_timestamp(ts: Any) -> str:
    try:
        tz = ZoneInfo(getattr(settings, "TIMEZONE", "UTC"))
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return str(ts.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"))


@router.get("/", response_model=LogsPublic)
async def read_logs(
    session: SessionDep,
    current_user: CurrentUser,
    skip: int = 0,
    limit: int = 100,
    search: str = "",
    action: str = "",
    severity: str = "",
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> Any:
    """List audit logs, newest first. Requires an active superuser.

    Filter by username or message text, exact action or severity, and inclusive
    date bounds. Returns a paginated list and the total number of matching logs.
    Timestamps are displayed in the application's configured time zone.
    """
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Not enough privileges")

    query = select(AuditLog)
    if search:
        query = query.where(
            or_(
                col(AuditLog.username).contains(search),
                col(AuditLog.message).contains(search),
            )
        )
    if action:
        query = query.where(col(AuditLog.action) == action)
    if severity:
        query = query.where(col(AuditLog.severity) == severity)
    if from_date is not None:
        fd = (
            from_date.replace(tzinfo=None)
            if from_date.tzinfo is not None
            else from_date
        )
        query = query.where(col(AuditLog.timestamp) >= fd)
    if to_date is not None:
        td = to_date.replace(tzinfo=None) if to_date.tzinfo is not None else to_date
        query = query.where(col(AuditLog.timestamp) <= td)

    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()

    logs = (
        await session.exec(
            query.order_by(col(AuditLog.timestamp).desc()).offset(skip).limit(limit)
        )
    ).all()

    data = [
        LogPublic.model_validate(
            log, update={"timestamp": _fmt_timestamp(log.timestamp)}
        )
        for log in logs
    ]
    return LogsPublic(data=data, count=count)

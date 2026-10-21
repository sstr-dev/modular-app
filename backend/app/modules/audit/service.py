import re
from datetime import datetime
from typing import Any

from sqlmodel import col, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.audit.exceptions import DomainError
from app.modules.audit.models import AuditLog
from app.modules.users import models as users_models

_SENSITIVE_TOKEN = re.compile(
    "(password|secret|community|pre-shared-key|preshared-key|key)(\\s+)\\S+",
    re.IGNORECASE,
)


def redact_sensitive(text: str) -> str:
    """Mask credential-like values (password/secret/community/key lines) before logging."""
    return _SENSITIVE_TOKEN.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)


async def write_audit_log(
    session: AsyncSession,
    username: str,
    action: str,
    *,
    client_ip: str = "",
    message: str = "",
    severity: str = "INFO",
) -> None:
    entry = AuditLog(
        username=username,
        action=action,
        client_ip=client_ip,
        message=message,
        severity=severity,
    )
    session.add(entry)
    await session.commit()


async def handle_read_logs(
    *,
    session: AsyncSession,
    current_user: users_models.User,
    skip: int,
    limit: int,
    search: str,
    action: str,
    severity: str,
    from_date: datetime | None,
    to_date: datetime | None,
) -> Any:
    """List audit logs, newest first. Requires an active superuser.

    Filter by username or message text, exact action or severity, and inclusive
    date bounds. Returns a paginated list and the total number of matching logs.
    Timestamps are displayed in the application's configured time zone.
    """
    if not current_user.is_superuser:
        raise DomainError(status_code=403, detail="Not enough privileges")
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
    data = list(logs)
    return {"data": data, "count": count}

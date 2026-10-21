from datetime import UTC, datetime

from sqlmodel import Field

from app.core.models import ORMModel


class AuditLog(ORMModel, table=True):
    __tablename__ = "auditlog"
    id: int | None = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    severity: str = Field(default="INFO")
    username: str
    client_ip: str = Field(default="")
    action: str
    message: str = Field(default="")

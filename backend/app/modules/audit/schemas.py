from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from pydantic import field_serializer

from app.core.schemas import Schema
from app.modules.audit.config import get_settings


class LogPublic(Schema):
    id: int
    timestamp: datetime
    severity: str
    username: str
    client_ip: str
    action: str
    message: str

    @field_serializer("timestamp")
    def serialize_timestamp(self, value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(ZoneInfo(get_settings().TIMEZONE)).strftime(
            "%Y-%m-%d %H:%M:%S %Z"
        )


class LogsPublic(Schema):
    data: list[LogPublic]
    count: int

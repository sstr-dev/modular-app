from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import field_validator

from app.core.config import ModuleSettings


class AuditSettings(ModuleSettings):
    TIMEZONE: str = "UTC"

    @field_validator("TIMEZONE")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value


@lru_cache
def get_settings() -> AuditSettings:
    return AuditSettings()

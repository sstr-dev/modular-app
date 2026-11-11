"""Production settings used by the schedule projection."""

import re
from functools import lru_cache

from pydantic import Field, field_validator

from app.core.config import ModuleSettings


class ProductionSettings(ModuleSettings):
    # Operator time between two plates on one printer (remove plate, confirm).
    PRODUCTION_CHANGEOVER_MINUTES: int = Field(default=15, ge=0, le=240)
    # Hours when operators confirm plates, server local time; empty = always.
    PRODUCTION_STAFFED_HOURS: str = "06:00-22:00"
    # Duration assumed for files without a slicer estimate.
    PRODUCTION_DEFAULT_PRINT_MINUTES: int = Field(default=60, ge=1, le=10080)

    @field_validator("PRODUCTION_STAFFED_HOURS")
    @classmethod
    def hours(cls, value: str) -> str:
        value = value.strip()
        if value and not re.fullmatch(
            r"([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d", value
        ):
            raise ValueError("Use HH:MM-HH:MM, e.g. 06:00-22:00, or leave empty")
        return value

    @property
    def staffed(self) -> tuple[int, int] | None:
        """Start and end in minutes after midnight, or None for always."""
        if not self.PRODUCTION_STAFFED_HOURS:
            return None
        start, end = self.PRODUCTION_STAFFED_HOURS.split("-")
        minutes = [int(part[:2]) * 60 + int(part[3:]) for part in (start, end)]
        return (minutes[0], minutes[1]) if minutes[0] != minutes[1] else None


@lru_cache
def get_settings() -> ProductionSettings:
    return ProductionSettings()

"""Smart-plug configuration per printer (`Printer.energy_meter`).

It lives on the printer, apart from the agent configuration: agents do not
need it and changing it must not bump the printer version. The plug is read
and switched through Home Assistant (`app.integrations.homeassistant`).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers.models import (
    Printer,
)

ENTITY = r"^[a-z_]+\.[a-z0-9_]+$"
# Entities that can switch the plug, called with <domain>.turn_on/turn_off.
SWITCH_ENTITY = r"^(switch|input_boolean)\.[a-z0-9_]+$"
# Factors to kWh and W.
ENERGY_UNITS = {"wh": 0.001, "kwh": 1.0, "mwh": 1000.0}
POWER_UNITS = {"w": 1.0, "kw": 1000.0}


class EnergyMeter(BaseModel):
    """Entities of the printer's smart plug; the energy meter is preferred.

    `switch_entity` turns the plug on and off (manually, never while printing);
    a plug may be configured for switching only.
    """

    model_config = ConfigDict(extra="forbid", **STRICT_RESPONSE_SCHEMA)
    source: Literal["homeassistant"] = "homeassistant"
    energy_entity: str | None = Field(default=None, max_length=255, pattern=ENTITY)
    power_entity: str | None = Field(default=None, max_length=255, pattern=ENTITY)
    switch_entity: str | None = Field(
        default=None, max_length=255, pattern=SWITCH_ENTITY
    )
    # Switch off after a completed print once every hotend is below
    # `auto_off_below_c`, at the earliest `auto_off_delay_minutes` after it.
    auto_off: bool = False
    # Also after failed or cancelled prints (default: left on for inspection).
    auto_off_after_failed: bool = False
    auto_off_below_c: float = Field(default=50, ge=20, le=150)
    auto_off_delay_minutes: int = Field(default=5, ge=0, le=240)

    @model_validator(mode="after")
    def some_entity(self) -> EnergyMeter:
        if not (self.energy_entity or self.power_entity or self.switch_entity):
            raise ValueError("Set an energy, power or switch entity")
        if self.auto_off and not self.switch_entity:
            raise ValueError("Automatic switch-off needs a switch entity")
        return self


def meter_of(printer: Printer) -> EnergyMeter | None:
    if not printer.energy_meter:
        return None
    try:
        return EnergyMeter.model_validate(printer.energy_meter)
    except ValidationError:
        return None

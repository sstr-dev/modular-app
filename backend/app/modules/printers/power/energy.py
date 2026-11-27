"""Measured print energy from a smart plug per printer, read via Home Assistant.

The backend reads Home Assistant's history when a print closes, so nothing has
to be captured while printing: the energy meter's readings at the print's start
and end give the consumption (resets of `total_increasing` meters are summed
across). Plugs exposing only power are integrated over the print instead.

This also works for prints the backend saw late, and recalculation can measure
older prints as long as Home Assistant's recorder keeps their history (default
10 days). Plugs update every few seconds to minutes, so the last interval of a
print can be missing from the reading. The client and the plug configuration
are in `home_assistant`, live values and switching in `live`.
"""

import logging
import math
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.integrations.contracts import EntityStates
from app.integrations.homeassistant import client
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.models import (
    Printer,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.printers.power.smart_plug import (
    ENERGY_UNITS,
    ENTITY,
    POWER_UNITS,
    SWITCH_ENTITY,
    EnergyMeter,
    meter_of,
)

logger = logging.getLogger(__name__)

# Calculation --------------------------------------------------------------


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


def _unit(
    entries: list[dict[str, Any]], factors: dict[str, float], default: str
) -> float:
    for entry in entries:
        attributes = entry.get("attributes")
        if isinstance(attributes, dict) and attributes.get("unit_of_measurement"):
            unit = str(attributes["unit_of_measurement"]).strip().lower()
            if unit not in factors:
                raise DomainError(status_code=422, detail=f"Unsupported unit {unit}")
            return factors[unit]
    return factors[default]


def samples(
    entries: list[dict[str, Any]], start: datetime
) -> list[tuple[datetime, float]]:
    """Numeric readings in time order; unavailable/unknown states are skipped.

    The first entry is the state at `start` and may have changed earlier.
    """
    result = []
    for entry in entries:
        value = _number(entry.get("state"))
        raw = entry.get("last_changed") or entry.get("last_updated")
        if value is None or not isinstance(raw, str):
            continue
        try:
            changed = _aware(datetime.fromisoformat(raw))
        except ValueError:
            continue
        result.append((max(changed, start), value))
    return result


def meter_delta(readings: list[tuple[datetime, float]]) -> float | None:
    """Consumption of an increasing meter; a drop counts as a reset to zero."""
    if len(readings) < 2:
        return None
    total = 0.0
    for (_, before), (_, after) in zip(readings, readings[1:], strict=False):
        total += after - before if after >= before else after
    return total


def power_integral(
    readings: list[tuple[datetime, float]], end: datetime
) -> float | None:
    """Watt-seconds of step-wise power readings up to `end`, in Wh."""
    if not readings:
        return None
    total = 0.0
    for index, (changed, watts) in enumerate(readings):
        until = readings[index + 1][0] if index + 1 < len(readings) else end
        seconds = (min(until, end) - changed).total_seconds()
        if seconds > 0 and watts > 0:
            total += watts * seconds
    return total / 3600


@dataclass
class Measurement:
    kwh: float
    method: Literal["energy", "power"]


async def measure(
    ha: EntityStates, meter: EnergyMeter, start: datetime, end: datetime
) -> Measurement | None:
    """Energy between start and end; None if the history has too few readings."""
    start, end = _aware(start), _aware(end)
    if end <= start:
        return None
    if meter.energy_entity:
        entries = await ha.history(meter.energy_entity, start, end)
        delta = meter_delta(samples(entries, start))
        if delta is not None:
            factor = _unit(entries, ENERGY_UNITS, "kwh")
            return Measurement(kwh=round(delta * factor, 5), method="energy")
    if meter.power_entity:
        entries = await ha.history(meter.power_entity, start, end)
        wh = power_integral(samples(entries, start), end)
        if wh is not None:
            factor = _unit(entries, POWER_UNITS, "w")
            return Measurement(kwh=round(wh * factor / 1000, 5), method="power")
    return None


async def measure_job(session: AsyncSession, job: PrintJob, printer: Printer) -> bool:
    """Set the closed print's measured energy once; failures are logged.

    Returns whether a value was set. Never raises, so usage booking and cost
    calculation continue with the estimate.
    """
    meter, ha = meter_of(printer), await client(session)
    if job.energy_kwh is not None or job.finished_at is None or not meter or not ha:
        return False
    try:
        result = await measure(ha, meter, job.started_at, job.finished_at)
    except DomainError as exc:
        session.add(
            PrinterLogEntry(
                printer_id=printer.id,
                kind="energy",
                note=f"Energy of {job.filename} not measured: {exc.detail}",
            )
        )
        return False
    except Exception as exc:
        logger.warning("Energy measurement failed (%s)", type(exc).__name__)
        return False
    if result is None:
        return False
    job.energy_kwh = result.kwh
    session.add(job)
    return True


# API ----------------------------------------------------------------------

router = APIRouter(
    prefix="/printer-energy",
    tags=["printers"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)


class EnergyStatus(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    enabled: bool
    reachable: bool = False
    version: str | None = None
    error: str | None = None


class EnergySensor(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    entity_id: str
    name: str
    kind: Literal["energy", "power", "switch"]
    unit: str | None = None
    state: str | None = None


class EnergyReading(BaseModel):
    """Current values of a printer's meter entities."""

    model_config = STRICT_RESPONSE_SCHEMA
    energy_kwh: float | None = None
    power_w: float | None = None
    energy_state: str | None = None
    power_state: str | None = None


async def _required() -> EntityStates:
    ha = await client()
    if ha is None:
        raise HTTPException(status_code=409, detail="Home Assistant is not configured")
    return ha


def _kind(state: dict[str, Any]) -> Literal["energy", "power", "switch"] | None:
    if re.match(SWITCH_ENTITY, str(state.get("entity_id") or "")):
        return "switch"
    attributes = state.get("attributes") or {}
    device_class = attributes.get("device_class")
    unit = str(attributes.get("unit_of_measurement") or "").lower()
    if device_class == "energy" or unit in ENERGY_UNITS:
        return "energy"
    if device_class == "power" or unit in POWER_UNITS:
        return "power"
    return None


@router.get("/status", response_model=EnergyStatus)
async def energy_status() -> EnergyStatus:
    ha = await client()
    if ha is None:
        return EnergyStatus(enabled=False)
    try:
        config = await ha.config()
    except DomainError as exc:
        return EnergyStatus(enabled=True, error=exc.detail)
    version = config.get("version")
    return EnergyStatus(
        enabled=True, reachable=True, version=str(version) if version else None
    )


@router.get("/sensors", response_model=list[EnergySensor])
async def energy_sensors() -> list[EnergySensor]:
    """Energy and power sensors and switches for choosing a printer's plug."""
    ha = await _required()
    states = await ha.states()
    result = []
    for state in states:
        entity = str(state.get("entity_id") or "")
        kind = _kind(state)
        if kind is None or not re.match(ENTITY, entity):
            continue
        attributes = state.get("attributes") or {}
        result.append(
            EnergySensor(
                entity_id=entity,
                name=str(attributes.get("friendly_name") or entity),
                kind=kind,
                unit=attributes.get("unit_of_measurement"),
                state=str(state.get("state")),
            )
        )
    return sorted(result, key=lambda item: (item.kind, item.name.lower()))


@router.get("/printers/{printer_id}/reading", response_model=EnergyReading)
async def energy_reading(printer_id: uuid.UUID, session: SessionDep) -> EnergyReading:
    """Read the printer's meter now, e.g. to test the configuration."""
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(status_code=404, detail="Printer not found")
    meter = meter_of(printer)
    if meter is None:
        raise HTTPException(status_code=409, detail="No energy meter configured")
    return await current_reading(await _required(), meter)


async def current_reading(ha: EntityStates, meter: EnergyMeter) -> EnergyReading:
    """Current meter and power values of the meter's entities."""
    result = EnergyReading()
    if meter.energy_entity:
        state = await ha.state(meter.energy_entity)
        result.energy_state = str(state.get("state"))
        value = _number(state.get("state"))
        if value is not None:
            result.energy_kwh = value * _unit([state], ENERGY_UNITS, "kwh")
    if meter.power_entity:
        state = await ha.state(meter.power_entity)
        result.power_state = str(state.get("state"))
        value = _number(state.get("state"))
        if value is not None:
            result.power_w = value * _unit([state], POWER_UNITS, "w")
    return result

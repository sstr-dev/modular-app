"""Measured print energy from a smart plug per printer, read via Home Assistant.

The backend reads Home Assistant's history when a print closes, so nothing has
to be captured while printing: the energy meter's readings at the print's start
and end give the consumption (resets of `total_increasing` meters are summed
across). Plugs exposing only power are integrated over the print instead.

This also works for prints the backend saw late, and recalculation can measure
older prints as long as Home Assistant's recorder keeps their history (default
10 days). Plugs update every few seconds to minutes, so the last interval of a
print can be missing from the reading.

The meter configuration lives on the printer (`Printer.energy_meter`), apart
from the agent configuration: agents do not need it and changing it must not
bump the printer version. Home Assistant's URL and token come from the settings
page (printers/settings.py) or the environment.
"""

import asyncio
import logging
import math
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.inventory.base import request_json
from app.modules.printers.models import (
    Printer,
    PrinterCostSettings,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

logger = logging.getLogger(__name__)
if TYPE_CHECKING:
    from app.modules.printers.settings import HomeAssistantConfig

LABEL = "Home Assistant"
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


# Home Assistant -----------------------------------------------------------


class HomeAssistant:
    def __init__(self, url: str, token: str, timeout: float):
        self.base = url
        self.headers = {"Authorization": f"Bearer {token}"}
        self.timeout = timeout

    async def call_service(self, domain: str, service: str, entity: str) -> None:
        await request_json(
            LABEL,
            "POST",
            f"{self.base}/api/services/{domain}/{service}",
            timeout=self.timeout,
            headers=self.headers,
            json={"entity_id": entity},
        )

    async def notify(
        self, target: str, title: str, message: str, url: str | None = None
    ) -> None:
        """Send through a notify service, e.g. notify.mobile_app_<device>."""
        body: dict[str, Any] = {"title": title, "message": message}
        if url:
            body["data"] = {"url": url, "clickAction": url}
        await request_json(
            LABEL,
            "POST",
            f"{self.base}/api/services/notify/{target}",
            timeout=self.timeout,
            headers=self.headers,
            json=body,
        )

    async def get(self, path: str, **params: str) -> Any:
        return await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers=self.headers,
            params=params or None,
        )

    async def config(self) -> dict[str, Any]:
        data = await self.get("/api/config")
        return data if isinstance(data, dict) else {}

    async def notify_services(self) -> list[str]:
        """Names of the notify services (`notify.<name>`), sorted."""
        data = await self.get("/api/services")
        for item in data or []:
            if isinstance(item, dict) and item.get("domain") == "notify":
                services = item.get("services")
                if isinstance(services, dict):
                    return sorted(str(name) for name in services)
        return []

    async def states(self) -> list[dict[str, Any]]:
        data = await self.get("/api/states")
        return [item for item in data or [] if isinstance(item, dict)]

    async def state(self, entity: str) -> dict[str, Any]:
        data = await self.get(f"/api/states/{entity}")
        return data if isinstance(data, dict) else {}

    async def history(
        self, entity: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        """States of one entity, starting with its state at `start`."""
        data = await self.get(
            f"/api/history/period/{quote(start.isoformat(), safe='')}",
            filter_entity_id=entity,
            end_time=end.isoformat(),
            minimal_response="",
            significant_changes_only="0",
        )
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            return []
        return [item for item in data[0] if isinstance(item, dict)]


def client_for(config: HomeAssistantConfig) -> HomeAssistant | None:
    if not config.url or not config.token:
        return None
    return HomeAssistant(
        config.url, config.token.get_secret_value(), config.timeout_seconds
    )


async def client(session: AsyncSession | None = None) -> HomeAssistant | None:
    from app.modules.printers.settings import home_assistant_config

    return client_for(await home_assistant_config(session))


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
    ha: HomeAssistant, meter: EnergyMeter, start: datetime, end: datetime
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


async def _required() -> HomeAssistant:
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
    try:
        states = await ha.states()
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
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
    try:
        return await current_reading(await _required(), meter)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


async def current_reading(ha: HomeAssistant, meter: EnergyMeter) -> EnergyReading:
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


# Live values for the dashboard ---------------------------------------------

live_router = APIRouter(
    prefix="/printer-dashboard",
    tags=["printers"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
# Many open dashboards share one Home Assistant round per process.
LIVE_TTL = timedelta(seconds=5)
_live: tuple[datetime, list[PrinterEnergy]] | None = None
# Meter reading at the start of open prints, by job id.
_job_start: dict[uuid.UUID, float | None] = {}


class PrinterEnergy(BaseModel):
    """Live smart-plug values of one printer and its running print."""

    model_config = STRICT_RESPONSE_SCHEMA
    printer_id: uuid.UUID
    power_w: float | None = None
    meter_kwh: float | None = None
    # Energy of the open print so far (meter now minus meter at its start).
    job_id: uuid.UUID | None = None
    job_energy_kwh: float | None = None
    job_energy_cost: float | None = None
    currency: str | None = None
    # Whether a switch is configured; its state is read for online printers.
    switchable: bool = False
    switch_state: Literal["on", "off"] | None = None
    # Printers that are not online are not queried (no values).
    printer_online: bool = False
    error: str | None = None


async def _start_reading(
    ha: HomeAssistant, meter: EnergyMeter, job: PrintJob
) -> float | None:
    if job.id not in _job_start:
        start = _aware(job.started_at)
        entries = await ha.history(
            meter.energy_entity or "", start, start + timedelta(seconds=1)
        )
        readings = samples(entries, start)
        _job_start[job.id] = (
            readings[0][1] * _unit(entries, ENERGY_UNITS, "kwh") if readings else None
        )
    return _job_start[job.id]


async def live_energy(session: AsyncSession) -> list[PrinterEnergy]:
    ha = await client(session)
    if ha is None:
        return []
    printers = [
        (printer, meter)
        for printer in (await session.exec(select(Printer))).all()
        if (meter := meter_of(printer)) is not None
    ]
    if not printers:
        return []
    jobs = {
        job.printer_id: job
        for job in (
            await session.exec(
                select(PrintJob)
                .where(col(PrintJob.finished_at).is_(None))
                .order_by(col(PrintJob.started_at))
            )
        ).all()
    }
    open_ids = {job.id for job in jobs.values()}
    for job_id in [key for key in _job_start if key not in open_ids]:
        del _job_start[job_id]
    settings = await session.get(PrinterCostSettings, 1) or PrinterCostSettings()
    online = await _online_printers(session)

    async def one(printer: Printer, meter: EnergyMeter) -> PrinterEnergy:
        item = PrinterEnergy(
            printer_id=printer.id,
            switchable=bool(meter.switch_entity),
            printer_online=printer.id in online,
        )
        if not item.printer_online:
            return item
        try:
            if meter.switch_entity:
                state = (await ha.state(meter.switch_entity)).get("state")
                item.switch_state = state if state in ("on", "off") else None
            reading = await current_reading(ha, meter)
            item.power_w, item.meter_kwh = reading.power_w, reading.energy_kwh
            job = jobs.get(printer.id)
            if job is not None and meter.energy_entity and reading.energy_kwh:
                item.job_id = job.id
                start = await _start_reading(ha, meter, job)
                if start is not None and reading.energy_kwh >= start:
                    item.job_energy_kwh = round(reading.energy_kwh - start, 4)
                    item.job_energy_cost = round(
                        item.job_energy_kwh * settings.energy_price_per_kwh, 4
                    )
                    item.currency = settings.currency
        except DomainError as exc:
            item.error = exc.detail
        return item

    return list(await asyncio.gather(*(one(*entry) for entry in printers)))


async def _live_views(
    session: AsyncSession, printer_id: uuid.UUID | None = None
) -> list[Any]:
    # Imported here: the dashboard module imports schemas, which import costs.
    from app.modules.printers.dashboard import overview

    board = await overview(session, 0, 1000, None, printer_id, True)
    return board.data


async def _online_printers(session: AsyncSession) -> set[uuid.UUID]:
    return {
        view.id for view in await _live_views(session) if view.connection == "online"
    }


@live_router.get("/energy", response_model=list[PrinterEnergy])
async def read_live_energy(session: SessionDep) -> Any:
    """Current power of printers with a smart plug and their running print's energy.

    Empty without Home Assistant or energy meters. Cached for a few seconds.
    """
    global _live
    now = datetime.now(UTC)
    if _live is None or now - _live[0] > LIVE_TTL:
        _live = (now, await live_energy(session))
    return _live[1]


async def printing(session: AsyncSession, printer: Printer) -> bool:
    """An open recorded print or a live printing/paused state."""
    open_job = (
        await session.exec(
            select(PrintJob.id).where(
                PrintJob.printer_id == printer.id,
                col(PrintJob.finished_at).is_(None),
            )
        )
    ).first()
    views = await _live_views(session, printer.id)
    return open_job is not None or any(
        view.state in ("printing", "paused") for view in views
    )


async def switch(
    session: AsyncSession,
    printer: Printer,
    action: Literal["on", "off"],
    actor: str | None,
    note: str | None = None,
) -> None:
    """Switch the plug; off is refused while printing. Logs the action.

    `note` marks automatic switching (log kind power_off, event
    printers.powered_off); manual switching is logged as a command.
    """
    global _live
    meter = meter_of(printer)
    if meter is None or not meter.switch_entity:
        raise DomainError(status_code=409, detail="No switch configured")
    ha = await client(session)
    if ha is None:
        raise DomainError(status_code=409, detail="Home Assistant is not configured")
    if action == "off" and await printing(session, printer):
        raise DomainError(
            status_code=409,
            detail="The printer is printing; finish or cancel the print first",
        )
    domain = meter.switch_entity.split(".", 1)[0]
    await ha.call_service(domain, f"turn_{action}", meter.switch_entity)
    _live = None
    # Imported here like the dashboard (schemas import costs, which import us).
    from app.modules.printers.service import record_operation

    await record_operation(
        session,
        printer,
        "power_off" if note else "command",
        actor,
        note or f"Power {action} ({meter.switch_entity})",
    )


@live_router.post(
    "/{printer_id}/power/{action}",
    response_model=Message,
    responses={409: {"model": ErrorResponse}, 502: {"model": ErrorResponse}},
)
async def switch_power(
    printer_id: uuid.UUID,
    action: Literal["on", "off"],
    session: SessionDep,
    user: Annotated[User, Depends(require_permission("printers:operate"))],
) -> Message:
    """Switch the printer's smart plug via Home Assistant.

    Switching off is refused while a print is open or the printer reports
    printing or paused.
    """
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(status_code=404, detail="Printer not found")
    try:
        await switch(session, printer, action, user.email)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return Message(message=f"Power {action} sent")

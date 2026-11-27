"""Live smart-plug values for the dashboard and switching the plug."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Message
from app.integrations.contracts import EntityStates
from app.integrations.homeassistant import client
from app.modules.printers.models import (
    Printer,
    PrinterCostSettings,
    PrintJob,
)
from app.modules.printers.power.energy import (
    _aware,
    _unit,
    current_reading,
    samples,
)
from app.modules.printers.power.smart_plug import (
    ENERGY_UNITS,
    EnergyMeter,
    meter_of,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

logger = logging.getLogger(__name__)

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
    # Whether a switch is configured; its state is read for every printer
    # (an offline printer with the switch off is shown as powered off).
    switchable: bool = False
    switch_state: Literal["on", "off"] | None = None
    # Only the switch is read for printers that are not online.
    printer_online: bool = False
    error: str | None = None


async def _start_reading(
    ha: EntityStates, meter: EnergyMeter, job: PrintJob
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
        try:
            if meter.switch_entity:
                state = (await ha.state(meter.switch_entity)).get("state")
                item.switch_state = state if state in ("on", "off") else None
            if not item.printer_online:
                return item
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
    from app.modules.printers.dashboard.overview import overview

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
    from app.modules.printers.printer_log import record_operation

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
    await switch(session, printer, action, user.email)
    return Message(message=f"Power {action} sent")

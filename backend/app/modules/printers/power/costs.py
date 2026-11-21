"""Print cost calculation: material, energy and machine time.

- Material: grams per tool times the price per kg of the tool's filament
  profile, else of the material (filament library), else the default price.
  Lengths are converted with the profile's diameter and density, else the
  default diameter and the material's density.
- Energy: the print's measured energy (`PrintJob.energy_kwh`, e.g. from a smart
  plug), else the printer's average power draw times the print duration.
- Machine: print hours times the printer's hourly rate (depreciation,
  maintenance).

A closed print gets a snapshot (`PrintJob.cost`) so later price changes do not
rewrite history; recalculation is explicit. Failed and cancelled prints keep
their cost: the material and time were spent.
"""

import logging
import math
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.models import (
    FilamentProfile,
    FilamentType,
    Printer,
    PrinterCostSettings,
    PrintFile,
    PrintJob,
)
from app.modules.printers.power import energy
from app.modules.printers.power.home_assistant import EnergyMeter
from app.modules.rbac.dependencies import require_permission

logger = logging.getLogger(__name__)

# g/cm³; matched as a substring of the material name, first match wins.
DENSITIES: tuple[tuple[str, float], ...] = (
    ("PETG", 1.27),
    ("PCTG", 1.23),
    ("ASA", 1.07),
    ("ABS", 1.04),
    ("TPU", 1.21),
    ("PC", 1.20),
    ("PA", 1.14),
    ("NYLON", 1.14),
    ("PVA", 1.23),
    ("HIPS", 1.04),
    ("PLA", 1.24),
)
DEFAULT_DENSITY = 1.24


class PrintCost(BaseModel):
    """Cost of a print or an estimate; amounts in `currency`.

    `material` is None when the filament weight is unknown; `total` then covers
    energy and machine time only.
    """

    model_config = STRICT_RESPONSE_SCHEMA
    currency: str
    hours: float
    material_g: float | None = None
    material: float | None = None
    energy_kwh: float | None = None
    energy_source: Literal["measured", "estimated"] | None = None
    energy: float | None = None
    machine: float = 0.0
    total: float
    calculated_at: datetime | None = None


@dataclass
class Usage:
    """One tool's filament: material name, amounts and filament profile."""

    material: str | None
    used_g: Any = None
    used_mm: Any = None
    profile_id: uuid.UUID | str | None = None
    # Price of the booked spool; wins over profile and material prices.
    price_per_kg: float | None = None


@dataclass
class CostContext:
    settings: PrinterCostSettings
    materials: dict[str, FilamentType] = field(default_factory=dict)
    profiles: dict[uuid.UUID, FilamentProfile] = field(default_factory=dict)

    def _material(self, name: str | None) -> FilamentType | None:
        return self.materials.get(name.strip().lower()) if name else None

    def profile(self, profile_id: uuid.UUID | str | None) -> FilamentProfile | None:
        if not profile_id:
            return None
        try:
            return self.profiles.get(uuid.UUID(str(profile_id)))
        except ValueError:
            return None

    def price_per_kg(
        self, material: str | None, profile: FilamentProfile | None = None
    ) -> float:
        if profile is not None and profile.price_per_kg is not None:
            return profile.price_per_kg
        item = self._material(material)
        if item is not None and item.price_per_kg is not None:
            return item.price_per_kg
        return self.settings.filament_price_per_kg

    def density(
        self, material: str | None, profile: FilamentProfile | None = None
    ) -> float:
        if profile is not None and profile.density:
            return profile.density
        item = self._material(material)
        if item is not None and item.density:
            return item.density
        upper = (material or "").upper()
        return next(
            (value for key, value in DENSITIES if key in upper), DEFAULT_DENSITY
        )

    def grams(
        self,
        material: str | None,
        used_g: object,
        used_mm: object,
        profile: FilamentProfile | None = None,
    ) -> float | None:
        if isinstance(used_g, int | float) and used_g > 0:
            return float(used_g)
        if not isinstance(used_mm, int | float) or used_mm <= 0:
            return None
        diameter = (
            profile.diameter_mm
            if profile is not None and profile.diameter_mm
            else self.settings.filament_diameter_mm
        )
        radius_cm = diameter / 20
        return math.pi * radius_cm**2 * (used_mm / 10) * self.density(material, profile)


def _positive(value: object) -> bool:
    return isinstance(value, int | float) and value > 0


async def load_settings(session: AsyncSession) -> PrinterCostSettings:
    return await session.get(PrinterCostSettings, 1) or PrinterCostSettings()


async def load_context(session: AsyncSession) -> CostContext:
    types = (await session.exec(select(FilamentType))).all()
    profiles = (await session.exec(select(FilamentProfile))).all()
    return CostContext(
        settings=await load_settings(session),
        materials={item.name.lower(): item for item in types},
        profiles={item.id: item for item in profiles},
    )


def calculate(
    ctx: CostContext,
    *,
    seconds: float | None,
    usage: list[Usage],
    power_watts: float | None,
    hourly_rate: float | None,
    measured_kwh: float | None = None,
) -> PrintCost:
    """Cost from duration and per-tool usage."""
    settings = ctx.settings
    hours = max(0.0, seconds or 0.0) / 3600
    grams_total = material_cost = 0.0
    weighed = False
    for entry in usage:
        profile = ctx.profile(entry.profile_id)
        grams = ctx.grams(entry.material, entry.used_g, entry.used_mm, profile)
        if grams is None:
            continue
        weighed = True
        grams_total += grams
        price = (
            entry.price_per_kg
            if entry.price_per_kg is not None
            else ctx.price_per_kg(entry.material, profile)
        )
        material_cost += grams / 1000 * price
    watts = settings.power_watts if power_watts is None else power_watts
    kwh: float | None
    source: Literal["measured", "estimated"] | None
    if measured_kwh is not None and measured_kwh >= 0:
        kwh, source = measured_kwh, "measured"
    elif hours:
        kwh, source = watts * hours / 1000, "estimated"
    else:
        kwh, source = None, None
    energy = kwh * settings.energy_price_per_kwh if kwh is not None else None
    rate = settings.hourly_rate if hourly_rate is None else hourly_rate
    machine = hours * rate
    return PrintCost(
        currency=settings.currency,
        hours=round(hours, 4),
        material_g=round(grams_total, 2) if weighed else None,
        material=round(material_cost, 4) if weighed else None,
        energy_kwh=round(kwh, 4) if kwh is not None else None,
        energy_source=source,
        energy=round(energy, 4) if energy is not None else None,
        machine=round(machine, 4),
        total=round((material_cost if weighed else 0.0) + (energy or 0.0) + machine, 4),
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def job_cost(ctx: CostContext, job: PrintJob, printer: Printer) -> PrintCost:
    """Cost of a recorded print from its booked per-tool usage."""
    seconds = job.print_duration
    if seconds is None and job.finished_at is not None:
        seconds = (_aware(job.finished_at) - _aware(job.started_at)).total_seconds()
    usage = [
        Usage(
            entry.get("material"),
            entry.get("used_g"),
            entry.get("used_mm"),
            entry.get("profile_id"),
            entry.get("price_per_kg"),
        )
        for entry in job.filament_usage or []
        if isinstance(entry, dict)
    ]
    if not usage and _positive(job.filament_used_mm):
        # Measured total without a per-tool split (multi-tool without file).
        usage = [
            Usage(
                printer.loaded_material,
                None,
                job.filament_used_mm,
                printer.profile_id,
            )
        ]
    cost = calculate(
        ctx,
        seconds=seconds,
        usage=usage,
        power_watts=printer.power_watts,
        hourly_rate=printer.hourly_rate,
        measured_kwh=job.energy_kwh,
    )
    cost.calculated_at = get_datetime_utc()
    return cost


def file_estimate(
    ctx: CostContext, item: PrintFile, printer: Printer | None = None
) -> PrintCost | None:
    """Expected cost of printing a file once (one plate); None without data."""
    from app.modules.printers.inventory.usage import planned_tools

    # With a printer, its tools' profiles price the matching slicer tools.
    profiles = (
        {tool["index"]: tool.get("profile_id") for tool in printer.tools}
        if printer
        else {}
    )
    usage = [
        Usage(
            tool.get("filament_type") or item.filament_type,
            tool.get("used_g"),
            tool.get("used_mm"),
            profiles.get(tool.get("index")),
        )
        for tool in planned_tools(item)
    ]
    if not item.estimated_seconds and not usage:
        return None
    return calculate(
        ctx,
        seconds=item.estimated_seconds,
        usage=usage,
        power_watts=printer.power_watts if printer else None,
        hourly_rate=printer.hourly_rate if printer else None,
    )


async def snapshot(session: AsyncSession, job: PrintJob, printer: Printer) -> None:
    """Store the job's cost; never raises so usage booking is not affected."""
    try:
        job.cost = job_cost(await load_context(session), job, printer).model_dump(
            mode="json"
        )
    except Exception as exc:
        logger.warning("Print cost calculation failed (%s)", type(exc).__name__)


# API -----------------------------------------------------------------------

router = APIRouter(
    prefix="/printer-costs",
    tags=["printers"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
admin = [Depends(get_current_active_superuser)]


class CostSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    energy_price_per_kwh: float = Field(ge=0, le=100)
    filament_price_per_kg: float = Field(ge=0, le=100_000)
    power_watts: float = Field(ge=0, le=100_000)
    hourly_rate: float = Field(ge=0, le=100_000)
    filament_diameter_mm: float = Field(gt=0, le=10)


class CostSettingsPublic(CostSettingsInput):
    model_config = ConfigDict(from_attributes=True)


class PrinterCostInput(BaseModel):
    """Null uses the default of the cost settings; no meter estimates energy."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    power_watts: float | None = Field(default=None, ge=0, le=100_000)
    hourly_rate: float | None = Field(default=None, ge=0, le=100_000)
    energy_meter: EnergyMeter | None = None


class PrinterCostPublic(PrinterCostInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str

    @field_validator("energy_meter", mode="before")
    @classmethod
    def stored_meter(cls, value: object) -> EnergyMeter | None:
        # Ignore stored meters that no longer validate instead of failing.
        try:
            return EnergyMeter.model_validate(value) if value else None
        except ValidationError:
            return None


class RecalculateResult(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    updated: int
    measured: int = 0


@router.get(
    "/settings",
    response_model=CostSettingsPublic,
    dependencies=[Depends(require_permission("printers:read"))],
)
async def read_settings(session: SessionDep) -> Any:
    return await load_settings(session)


@router.put("/settings", response_model=CostSettingsPublic, dependencies=admin)
async def update_settings(body: CostSettingsInput, session: SessionDep) -> Any:
    """Change prices; recorded prints keep their cost until recalculated."""
    item = await session.get(PrinterCostSettings, 1) or PrinterCostSettings(id=1)
    for name, value in body.model_dump().items():
        setattr(item, name, value)
    session.add(item)
    await commit(session)
    return item


@router.get("/printers", response_model=list[PrinterCostPublic], dependencies=admin)
async def list_printer_costs(session: SessionDep) -> Any:
    return (await session.exec(select(Printer).order_by(col(Printer.name)))).all()


@router.put(
    "/printers/{printer_id}", response_model=PrinterCostPublic, dependencies=admin
)
async def update_printer_costs(
    printer_id: uuid.UUID, body: PrinterCostInput, session: SessionDep
) -> Any:
    """Power draw and hourly rate of one printer; does not bump its version."""
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(status_code=404, detail="Printer not found")
    printer.power_watts = body.power_watts
    printer.hourly_rate = body.hourly_rate
    printer.energy_meter = (
        body.energy_meter.model_dump(mode="json") if body.energy_meter else None
    )
    session.add(printer)
    await commit(session)
    return printer


@router.post("/recalculate", response_model=RecalculateResult, dependencies=admin)
async def recalculate(
    session: SessionDep,
    printer_id: uuid.UUID | None = None,
    only_missing: Annotated[bool, Query()] = True,
    measure: Annotated[bool, Query()] = True,
) -> RecalculateResult:
    """Recalculate closed prints with current prices (all or those without cost).

    With `measure`, prints without measured energy on printers with an energy
    meter are measured first (as far as Home Assistant keeps their history).
    """
    ctx = await load_context(session)
    query = select(PrintJob).where(col(PrintJob.finished_at).is_not(None))
    if printer_id is not None:
        query = query.where(PrintJob.printer_id == printer_id)
    printers: dict[uuid.UUID, Printer | None] = {}
    updated = measured = 0
    for job in (await session.exec(query)).all():
        # Filtered here: JSON columns may hold SQL NULL or JSON null.
        if only_missing and job.cost:
            continue
        if job.printer_id not in printers:
            printers[job.printer_id] = await session.get(Printer, job.printer_id)
        printer = printers[job.printer_id]
        if printer is None:
            continue
        if measure and await energy.measure_job(session, job, printer):
            measured += 1
        job.cost = job_cost(ctx, job, printer).model_dump(mode="json")
        session.add(job)
        updated += 1
    await commit(session)
    return RecalculateResult(updated=updated, measured=measured)

"""Optional Spoolman integration (https://github.com/Donkie/Spoolman).

Spoolman stays the source of truth for spools. This module reads spools for
selection, imports materials/colors into the filament library, and writes each
recorded print's measured filament length to the printer's assigned spool.
Disabled unless SPOOLMAN_URL is set; outages never affect printing.
"""

import logging
import uuid
from collections.abc import Callable
from typing import Any

import httpx2 as httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.event_bus import EventBus, EventScope
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.config import get_settings
from app.modules.printers.materials import color_hex
from app.modules.printers.models import (
    FilamentColor,
    FilamentType,
    Printer,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.rbac.dependencies import require_permission

logger = logging.getLogger(__name__)
USAGE_EVENTS = (
    "printers.print_completed",
    "printers.print_failed",
    "printers.print_cancelled",
)


class SpoolmanError(DomainError):
    def __init__(self, detail: str):
        super().__init__(status_code=502, detail=detail)


class SpoolmanStatus(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    enabled: bool
    reachable: bool = False
    version: str | None = None
    error: str | None = None


class Spool(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: int
    name: str
    vendor: str | None = None
    material: str | None = None
    color_hex: str | None = None
    remaining_weight: float | None = None
    initial_weight: float | None = None
    location: str | None = None


class ImportCounts(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    types_created: int
    colors_created: int


class SpoolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spool_id: int | None


# Client ----------------------------------------------------------------------


def enabled() -> bool:
    return bool(get_settings().SPOOLMAN_URL)


async def request(method: str, path: str, **kwargs) -> Any:
    settings = get_settings()
    if not settings.SPOOLMAN_URL:
        raise DomainError(status_code=409, detail="Spoolman is not configured")
    try:
        async with httpx.AsyncClient(
            timeout=settings.SPOOLMAN_TIMEOUT_SECONDS,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response = await client.request(
                method, f"{settings.SPOOLMAN_URL}/api/v1{path}", **kwargs
            )
    except httpx.HTTPError as exc:
        raise SpoolmanError(f"Spoolman is unreachable ({type(exc).__name__})") from exc
    if response.status_code == 404:
        raise DomainError(status_code=404, detail="Not found in Spoolman")
    if response.status_code >= 400:
        raise SpoolmanError(f"Spoolman returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise SpoolmanError("Spoolman returned invalid JSON") from exc


def to_spool(raw: dict) -> Spool:
    filament = raw.get("filament") or {}
    vendor = filament.get("vendor") or {}
    name = filament.get("name") or filament.get("material") or f"Spool {raw['id']}"
    return Spool(
        id=raw["id"],
        name=str(name)[:256],
        vendor=vendor.get("name"),
        material=filament.get("material"),
        color_hex=color_hex(filament.get("color_hex")),
        remaining_weight=raw.get("remaining_weight"),
        initial_weight=raw.get("initial_weight") or filament.get("weight"),
        location=raw.get("location") or None,
    )


async def status() -> SpoolmanStatus:
    if not enabled():
        return SpoolmanStatus(enabled=False)
    try:
        info = await request("GET", "/info")
    except DomainError as exc:
        return SpoolmanStatus(enabled=True, error=exc.detail)
    return SpoolmanStatus(enabled=True, reachable=True, version=info.get("version"))


async def list_spools() -> list[Spool]:
    rows = await request("GET", "/spool", params={"allow_archived": "false"})
    return [to_spool(row) for row in rows if isinstance(row, dict) and "id" in row]


async def import_filaments(session: AsyncSession) -> ImportCounts:
    """Create missing library materials and colors from Spoolman filaments."""
    filaments = await request("GET", "/filament")
    types = {
        item.name.lower(): item
        for item in (await session.exec(select(FilamentType))).all()
    }
    colors = {
        (item.type_id, item.name.lower())
        for item in (await session.exec(select(FilamentColor))).all()
    }
    counts = ImportCounts(types_created=0, colors_created=0)
    for filament in filaments:
        material = str(filament.get("material") or "").strip()[:64]
        if not material:
            continue
        kind = types.get(material.lower())
        if kind is None:
            kind = FilamentType(name=material)
            session.add(kind)
            await session.flush()
            types[material.lower()] = kind
            counts.types_created += 1
        name = str(filament.get("name") or "").strip()[:64]
        if name and (kind.id, name.lower()) not in colors:
            session.add(
                FilamentColor(
                    type_id=kind.id,
                    name=name,
                    hex_color=color_hex(filament.get("color_hex")),
                )
            )
            colors.add((kind.id, name.lower()))
            counts.colors_created += 1
    await commit(session)
    return counts


async def assign_spool(
    session: AsyncSession,
    printer_id: uuid.UUID,
    spool_id: int | None,
    actor: str | None,
) -> Printer:
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    label = "none"
    if spool_id is not None:
        spool = to_spool(await request("GET", f"/spool/{spool_id}"))
        label = f"#{spool.id} {spool.name}"
    printer.spoolman_spool_id = spool_id
    session.add(printer)
    session.add(
        PrinterLogEntry(
            printer_id=printer.id, kind="spoolman", note=f"Spool: {label}", actor=actor
        )
    )
    await commit(session)
    await session.refresh(printer)
    return printer


async def report_usage(session: AsyncSession, job_id: uuid.UUID) -> float | None:
    """Write a finished print's filament length to its printer's spool once."""
    job = await session.get(PrintJob, job_id)
    if job is None or job.spoolman_reported_mm is not None:
        return None
    printer = await session.get(Printer, job.printer_id)
    used = job.filament_used_mm or 0
    if printer is None or printer.spoolman_spool_id is None or used <= 0:
        return None
    try:
        await request(
            "PUT",
            f"/spool/{printer.spoolman_spool_id}/use",
            json={"use_length": round(used, 1)},
        )
    except DomainError as exc:
        session.add(
            PrinterLogEntry(
                printer_id=printer.id,
                kind="spoolman",
                note=f"Usage of {job.filename} not reported: {exc.detail}",
            )
        )
        await commit(session)
        raise
    job.spoolman_spool_id = printer.spoolman_spool_id
    job.spoolman_reported_mm = used
    session.add(job)
    await commit(session)
    return used


class SpoolmanReporter:
    """Reports usage when the print tracker closes a print (API process)."""

    def __init__(self, bus: EventBus, sessions: Callable[[], AsyncSession]):
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        for name in USAGE_EVENTS:
            self.scope.subscribe(name, self.receive)

    async def receive(self, _event: str, data, _caller=None) -> None:
        if not enabled():
            return
        try:
            async with self.sessions() as session:
                await report_usage(session, data.job_id)
        except Exception as exc:
            logger.warning("Spoolman usage report failed (%s)", type(exc).__name__)

    def close(self) -> None:
        self.scope.close()


# API -----------------------------------------------------------------------

router = APIRouter(
    prefix="/spoolman",
    tags=["spoolman"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/status", response_model=SpoolmanStatus)
async def read_status() -> Any:
    """Whether Spoolman is configured and reachable."""
    return await status()


@router.get("/spools", response_model=list[Spool])
async def read_spools() -> Any:
    """Active (not archived) spools."""
    return await domain_call(list_spools())


@router.post(
    "/import-filaments",
    response_model=ImportCounts,
    dependencies=[Depends(get_current_active_superuser)],
)
async def import_library(session: SessionDep) -> Any:
    """Add Spoolman materials and filament colors missing in the library."""
    return await domain_call(import_filaments(session))

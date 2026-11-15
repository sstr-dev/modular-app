"""Spool inventory API, library import and per-tool spool assignment."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.modules.audit.service import write_audit_log
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import inventory
from app.modules.printers.inventory import (
    filaman,
    local,
    references,
    stock,
    usage,
    weights,
)
from app.modules.printers.inventory.base import (
    LABELS,
    InventoryStatus,
    Spool,
    SpoolStatus,
    grams,
)
from app.modules.printers.models import (
    FilamentColor,
    FilamentProfile,
    FilamentType,
    LocalSpool,
    Printer,
    PrinterLogEntry,
    SpoolThreshold,
    TagBinding,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User


class ImportCounts(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    types_created: int
    colors_created: int


class SpoolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spool_id: int | None
    tool: int = Field(default=0, ge=0, lt=16)


async def import_filaments(session: AsyncSession) -> ImportCounts:
    """Create missing library materials and colors from inventory filaments."""
    if await inventory.active() is None:
        raise DomainError(
            status_code=409,
            detail="The local inventory uses the filament profiles; nothing to import",
        )
    filaments = await (await inventory.client(session)).filaments()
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
        material = filament.material.strip()[:64]
        if not material:
            continue
        kind = types.get(material.lower())
        if kind is None:
            kind = FilamentType(name=material)
            session.add(kind)
            await session.flush()
            types[material.lower()] = kind
            counts.types_created += 1
        name = filament.name.strip()[:64]
        if name and (kind.id, name.lower()) not in colors:
            session.add(
                FilamentColor(type_id=kind.id, name=name, hex_color=filament.color_hex)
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
    tool: int = 0,
) -> Printer:
    """Assign a spool of the active inventory to one tool, or clear it."""
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    if tool >= printer.tool_count:
        raise DomainError(status_code=422, detail="Unknown tool")
    from app.modules.printers.inventory.loading import follow
    from app.modules.printers.materials.profiles import profile_for_filament

    slot = printer.tools[tool]
    previous = (slot["spool_provider"], slot["spool_id"])
    provider, label, profile, spool = None, "none", None, None
    if spool_id is not None:
        provider = await inventory.mode()
        spool = await inventory.provider(provider, session).get_spool(spool_id)
        label = f"{LABELS[provider]} #{spool.id} {spool.title}"
        profile = await profile_for_filament(session, provider, spool.filament_id)
    # The tool's profile follows the spool's filament (none until synced).
    printer.set_tool(
        tool,
        spool_provider=provider,
        spool_id=spool_id,
        profile_id=profile.id if profile else None,
    )
    session.add(printer)
    prefix = f"T{tool} " if printer.tool_count > 1 else ""
    session.add(
        PrinterLogEntry(
            printer_id=printer.id,
            kind="spool",
            note=f"{prefix}Spool: {label}",
            actor=actor,
        )
    )
    await commit(session)
    await follow(session, printer, tool, spool, previous, actor)
    await session.refresh(printer)
    return printer


router = APIRouter(
    prefix="/spool-inventory",
    tags=["spool-inventory"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)


Operator = Annotated[User, Depends(require_permission("printers:operate"))]


@router.get("/status", response_model=InventoryStatus)
async def read_status(session: SessionDep) -> Any:
    """Inventory in use (FilaMan or Spoolman when configured, else the local
    one), whether it is reachable, last profile sync, pending bookings and
    references to spools of another inventory."""
    result = await inventory.status()
    if result.provider != inventory.LOCAL:
        result.last_sync_at = (
            await session.exec(
                select(func.max(FilamentProfile.synced_at)).where(
                    FilamentProfile.provider == result.provider
                )
            )
        ).one()
    result.pending_usage = len(await usage.pending_usage(session))
    result.foreign_references = await references.count(session)
    return result


@router.get("/references", response_model=list[references.SpoolReference])
async def read_references(session: SessionDep) -> Any:
    """Spools of another inventory still used by printer tools or NFC tags
    (e.g. after configuring FilaMan), with a suggested spool of the active one."""
    return await references.list_references(session)


@router.post(
    "/references/remap",
    response_model=references.RemapResult,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def remap_references(
    body: references.RemapInput, session: SessionDep, user: Operator
) -> Any:
    """Move references to spools of the active inventory (or clear them)."""
    return await references.remap(session, body, user.email)


async def decorate[S: Spool](
    session: AsyncSession, provider: str, spools: list[S]
) -> list[S]:
    """Profile link, low stock, web link and pending usage of listed spools."""
    from app.modules.printers.materials.profiles import link_spools

    spools = await stock.mark(
        session, provider, await link_spools(session, provider, spools)
    )
    pending = await usage.pending_by_spool(session, provider)
    for spool in spools:
        if provider != inventory.LOCAL and not spool.url:
            spool.url = await inventory.web_url(provider, spool.id)
        items = pending.get(spool.id, [])
        spool.pending_count = len(items)
        if items:
            weights = [
                item.used_g
                or (
                    grams(item.used_mm, spool.diameter_mm, spool.density)
                    if item.used_mm
                    else None
                )
                for item in items
            ]
            known = [value for value in weights if value]
            spool.pending_g = round(sum(known), 1) if known else None
    return spools


@router.get("/spools", response_model=list[Spool])
async def read_spools(session: SessionDep) -> Any:
    """Active (not archived) spools; `low_stock` marks spools at their
    threshold, `pending_g` usage that is not booked yet."""
    provider = await inventory.mode()
    listed = await inventory.provider(provider, session).list_spools()
    return await decorate(session, provider, listed)


@router.get("/statuses", response_model=list[SpoolStatus])
async def read_statuses(session: SessionDep) -> Any:
    """Spool statuses of the inventory in use (FilaMan, local); empty when the
    inventory has none (Spoolman)."""
    client = await inventory.client(session)
    return await client.statuses() if hasattr(client, "statuses") else []


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(min_length=1, max_length=32)


@router.put(
    "/spools/{spool_id}/status",
    response_model=Spool,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def set_spool_status(
    spool_id: int, body: StatusUpdate, session: SessionDep, user: Operator
) -> Any:
    """Change a spool's status (new, opened, drying, active, empty, archived)."""
    provider = await inventory.mode()
    client = inventory.provider(provider, session)
    if not hasattr(client, "set_status"):
        raise DomainError(
            status_code=409, detail=f"{LABELS[provider]} has no spool status"
        )
    known = {item.key for item in await client.statuses()}
    if body.status not in known:
        raise DomainError(status_code=422, detail="Unknown spool status")
    await client.set_status(spool_id, body.status, "Changed in modular-app")
    await write_audit_log(
        session,
        user.email,
        "inventory.spool_status",
        message=f"{LABELS[provider]} spool #{spool_id}: {body.status}",
    )
    await commit(session)
    spool = await client.get_spool(spool_id)
    return (await decorate(session, provider, [spool]))[0]


class SpoolThresholdUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # None uses the material's or the default threshold again; 0 disables.
    low_stock_g: float | None = Field(default=None, ge=0, le=100_000)


@router.put(
    "/spools/{spool_id}/low-stock",
    status_code=204,
    dependencies=[Depends(require_permission("printers:operate"))],
)
async def set_spool_threshold(
    spool_id: int, body: SpoolThresholdUpdate, session: SessionDep
) -> None:
    """Set or clear a spool's own low-stock threshold (grams)."""
    await stock.set_threshold(
        session, await inventory.mode(), spool_id, body.low_stock_g
    )
    await commit(session)


@router.post(
    "/import-filaments",
    response_model=ImportCounts,
    dependencies=[Depends(get_current_active_superuser)],
)
async def import_library(session: SessionDep) -> Any:
    """Add inventory materials and filament colors missing in the library."""
    return await import_filaments(session)


@router.post(
    "/spools/{spool_id}/measurement",
    response_model=weights.MeasurementResult,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def measure_spool(
    spool_id: int,
    body: weights.MeasurementInput,
    session: SessionDep,
    user: Operator,
) -> Any:
    """Preview (default) or apply a measured gross weight of a spool.

    `apply` writes it to the inventory (FilaMan measurement, Spoolman measure),
    which subtracts the spool's tare.
    """
    return await weights.measure_spool(session, spool_id, body, user.email)


@router.get("/pending-usage", response_model=list[usage.PendingUsage])
async def read_pending_usage(session: SessionDep) -> Any:
    """Usage bookings of recent prints that failed (not retried or dismissed)."""
    return await usage.pending_usage(session)


@router.post(
    "/pending-usage/{job_id}/{tool}/retry",
    response_model=usage.FilamentUsage,
    responses={404: {"model": ErrorResponse}},
)
async def retry_pending_usage(
    job_id: uuid.UUID,
    tool: int,
    session: SessionDep,
    user: Operator,
    force: bool = False,
) -> Any:
    """Send a failed usage booking to the inventory again.

    If the last attempt may have arrived, FilaMan is checked first; Spoolman
    cannot tell (409 unless `force`, which may book twice).
    """
    return await usage.retry_usage(session, job_id, tool, user.email, force)


@router.post(
    "/pending-usage/{job_id}/{tool}/dismiss",
    response_model=usage.FilamentUsage,
    responses={404: {"model": ErrorResponse}},
)
async def dismiss_pending_usage(
    job_id: uuid.UUID, tool: int, session: SessionDep, user: Operator
) -> Any:
    """Mark a failed usage booking as handled outside the app."""
    return await usage.dismiss_usage(session, job_id, tool, user.email)


@router.post(
    "/custom-fields/fill",
    response_model=list[filaman.StandardFieldFill],
    dependencies=[Depends(get_current_active_superuser)],
)
async def fill_standard_fields(
    session: SessionDep, apply: bool = False
) -> list[filaman.StandardFieldFill]:
    """Copy FilaMan custom field values (setting `filaman_custom_fields`) into
    empty FilaMan standard fields; `apply=false` only lists the changes.

    Existing standard values are never replaced; afterwards the profiles are
    synced again.
    """
    from app.modules.printers.materials.profiles import sync_profiles

    if await inventory.active() != "filaman":
        raise HTTPException(
            status_code=409, detail="FilaMan is not the active inventory"
        )
    changes = await filaman.fill_standard_fields(apply)
    if apply and changes:
        await sync_profiles(session)
    return changes


# Built-in inventory (used while no FilaMan/Spoolman is configured).


async def _local_only() -> None:
    name = await inventory.active()
    if name is not None:
        raise DomainError(
            status_code=409,
            detail=f"{LABELS[name]} is the active inventory: manage spools there",
        )


async def _local_public(session: AsyncSession, row: Any) -> local.LocalSpoolPublic:
    profile = (
        await session.get(FilamentProfile, row.profile_id) if row.profile_id else None
    )
    marked = await decorate(session, inventory.LOCAL, [local.public(row, profile)])
    return marked[0]


@router.get("/local-spools", response_model=list[local.LocalSpoolPublic])
async def read_local_spools(session: SessionDep, archived: bool = False) -> Any:
    """Spools of the local inventory with their own (stored) values."""
    rows = await local.list_rows(session, archived)
    return await decorate(
        session, inventory.LOCAL, [local.public(row, profile) for row, profile in rows]
    )


@router.post(
    "/local-spools",
    response_model=local.LocalSpoolPublic,
    status_code=201,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def create_local_spool(
    body: local.LocalSpoolValues, session: SessionDep, user: Operator
) -> Any:
    """Add a spool; empty fields inherit from the filament profile."""
    await _local_only()
    row = await local.save(session, body)
    await write_audit_log(
        session, user.email, "inventory.spool_created", message=f"Local spool #{row.id}"
    )
    await commit(session)
    return await _local_public(session, row)


@router.put(
    "/local-spools/{spool_id}",
    response_model=local.LocalSpoolPublic,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def update_local_spool(
    spool_id: int, body: local.LocalSpoolValues, session: SessionDep, user: Operator
) -> Any:
    """Replace a spool's own values (archive with `archived`)."""
    del user
    await _local_only()
    row = await session.get(LocalSpool, spool_id)
    if row is None:
        raise DomainError(status_code=404, detail="Spool not found")
    await local.save(session, body, row)
    await commit(session)
    return await _local_public(session, row)


@router.delete(
    "/local-spools/{spool_id}",
    status_code=204,
    responses={404: {"model": ErrorResponse}},
)
async def delete_local_spool(
    spool_id: int, session: SessionDep, user: Operator
) -> None:
    """Delete a spool with its tag assignments and threshold.

    Printer tools and past prints keep the spool number; prefer archiving.
    """
    await _local_only()
    row = await session.get(LocalSpool, spool_id)
    if row is None:
        raise DomainError(status_code=404, detail="Spool not found")
    for binding in (
        await session.exec(
            select(TagBinding).where(
                TagBinding.provider == inventory.LOCAL,
                TagBinding.spool_id == spool_id,
            )
        )
    ).all():
        await session.delete(binding)
    threshold = await session.get(SpoolThreshold, (inventory.LOCAL, spool_id))
    if threshold is not None:
        await session.delete(threshold)
    await session.delete(row)
    await write_audit_log(
        session,
        user.email,
        "inventory.spool_deleted",
        message=f"Local spool #{spool_id}",
    )
    await commit(session)

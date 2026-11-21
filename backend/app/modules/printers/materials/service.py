"""Filament library (materials, colors) and the filament loaded in a tool."""

import uuid
from typing import Any, Literal

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.printers.models import (
    FilamentColor,
    FilamentProfile,
    FilamentType,
    Printer,
)
from app.modules.printers.printer_log import record_operation
from app.modules.printers.service import get_printer, notify_dashboard


async def filament_library(session: AsyncSession) -> dict[str, Any]:
    types = (
        await session.exec(select(FilamentType).order_by(col(FilamentType.name)))
    ).all()
    colors = (
        await session.exec(select(FilamentColor).order_by(col(FilamentColor.name)))
    ).all()
    return {"types": types, "colors": colors}


async def create_filament_type(session: AsyncSession, name: str) -> FilamentType:
    exists = (
        await session.exec(select(FilamentType).where(FilamentType.name == name))
    ).first()
    if exists:
        raise DomainError(status_code=409, detail="Filament type already exists")
    item = FilamentType(name=name)
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def create_filament_color(
    session: AsyncSession, type_id: uuid.UUID, name: str, hex_color: str | None
) -> FilamentColor:
    if await session.get(FilamentType, type_id) is None:
        raise DomainError(status_code=404, detail="Filament type not found")
    exists = (
        await session.exec(
            select(FilamentColor).where(
                FilamentColor.type_id == type_id, FilamentColor.name == name
            )
        )
    ).first()
    if exists:
        raise DomainError(
            status_code=409, detail="Color already exists for this filament type"
        )
    item = FilamentColor(
        type_id=type_id, name=name, hex_color=hex_color.upper() if hex_color else None
    )
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def delete_filament(
    session: AsyncSession,
    model: type[FilamentType] | type[FilamentColor],
    item_id: uuid.UUID,
) -> None:
    """Delete a library entry; printers keep the stored name until edited."""
    item = await session.get(model, item_id)
    if item is None:
        raise DomainError(status_code=404, detail="Filament entry not found")
    if model is FilamentType:
        for color in (
            await session.exec(
                select(FilamentColor).where(FilamentColor.type_id == item_id)
            )
        ).all():
            await session.delete(color)
    await session.delete(item)
    await commit(session)


async def set_loaded_filament(
    session: AsyncSession,
    printer_id: uuid.UUID,
    material: str | None,
    color: str | None,
    actor: str | None,
    tool: int = 0,
    profile_id: uuid.UUID | None | Literal["keep"] = "keep",
) -> Printer:
    """Record what is loaded in a tool; values must exist in the filament library.

    `profile_id` sets or clears the tool's filament profile; "keep" leaves it.
    """
    printer = await get_printer(session, printer_id)
    if tool >= printer.tool_count:
        raise DomainError(status_code=422, detail="Unknown tool")
    material = material.strip() if material and material.strip() else None
    color = color.strip() if color and color.strip() else None
    if color and not material:
        raise DomainError(status_code=422, detail="A color requires a material")
    if material:
        kind = (
            await session.exec(
                select(FilamentType).where(FilamentType.name == material)
            )
        ).first()
        if kind is None:
            raise DomainError(status_code=422, detail="Unknown filament type")
        if (
            color
            and not (
                await session.exec(
                    select(FilamentColor).where(
                        FilamentColor.type_id == kind.id, FilamentColor.name == color
                    )
                )
            ).first()
        ):
            raise DomainError(
                status_code=422, detail="Unknown color for this filament type"
            )
    changes: dict[str, Any] = {"material": material, "color": color}
    profile = None
    if profile_id != "keep":
        if profile_id is not None:
            profile = await session.get(FilamentProfile, profile_id)
            if profile is None:
                raise DomainError(status_code=422, detail="Unknown filament profile")
        changes["profile_id"] = profile_id
    printer.set_tool(tool, **changes)
    session.add(printer)
    label = " ".join(value for value in (material, color) if value) or "cleared"
    if profile is not None:
        label += f" (profile {profile.name})"
    if printer.tool_count > 1:
        label = f"T{tool} {label}"
    await record_operation(session, printer, "material", actor, label)
    await session.refresh(printer)
    await notify_dashboard()
    return printer

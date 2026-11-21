"""Printers: list, read, create, update, delete; dashboard invalidation.

Agent commands and control are in `control`, the operational log in
`printer_log`, recorded print lists in `history.jobs`, the filament library in
`materials.service`.
"""

import uuid
from contextlib import suppress
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.store import communication_store
from app.modules.printers.agent_config import refresh_assignments
from app.modules.printers.models import Printer
from app.modules.printers.schemas import PrinterCreate, PrinterUpdate


async def notify_dashboard() -> None:
    with suppress(RedisError, OSError):
        async with communication_store() as store:
            await store.notify_dashboard()


async def paged(
    session: AsyncSession, query: Any, order: Any, skip: int, limit: int
) -> dict[str, Any]:
    """One page of `query` and the total count."""
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (await session.exec(query.order_by(*order).offset(skip).limit(limit))).all()
    return {"data": rows, "count": count}


async def list_printers(
    session: AsyncSession,
    skip: int,
    limit: int,
    group: str | None,
    active: bool | None = None,
) -> dict[str, Any]:
    query = select(Printer)
    if group is not None:
        query = query.where(Printer.group == group)
    if active is not None:
        query = query.where(Printer.is_active == active)
    return await paged(session, query, (Printer.name, Printer.id), skip, limit)


async def get_printer(session: AsyncSession, printer_id: uuid.UUID) -> Printer:
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    return printer


async def create_printer(session: AsyncSession, body: PrinterCreate) -> Printer:
    printer = Printer.model_validate(body)
    session.add(printer)
    await commit(session)
    await session.refresh(printer)
    await notify_dashboard()
    return printer


async def update_printer(
    session: AsyncSession, printer_id: uuid.UUID, body: PrinterUpdate
) -> Printer:
    printer = await get_printer(session, printer_id)
    if printer.version != body.version:
        raise DomainError(status_code=409, detail="Printer version conflict")
    if body.provider_parms is None and (
        body.provider != printer.provider
        or body.provider_variant != printer.provider_variant
    ):
        raise DomainError(
            status_code=422,
            detail="Changing provider or variant requires provider_parms",
        )
    values = body.model_dump(
        exclude={"version", "provider_parms", "merge_provider_parms"}
    )
    if values.get("tool_count") is None:
        values.pop("tool_count", None)
    if body.provider_parms is not None:
        if body.merge_provider_parms and body.provider == printer.provider:

            def merge(old: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
                result = dict(old)
                for key, value in patch.items():
                    result[key] = (
                        merge(result[key], value)
                        if isinstance(value, dict) and isinstance(result.get(key), dict)
                        else value
                    )
                return result

            values["provider_parms"] = merge(
                printer.provider_parms, body.provider_parms
            )
        else:
            values["provider_parms"] = body.provider_parms
    result = await session.exec(
        update(Printer)
        .where(col(Printer.id) == printer_id, col(Printer.version) == body.version)
        .values(**values, version=body.version + 1, updated_at=get_datetime_utc())
        .returning(Printer)
    )
    updated = result.scalar_one_or_none()
    if updated is None:
        raise DomainError(status_code=409, detail="Printer version conflict")
    await session.refresh(updated)
    updated.trim_tools()
    session.add(updated)
    await refresh_assignments(session, updated)
    await commit(session)
    await session.refresh(updated)
    await notify_dashboard()
    return updated


async def delete_printer(session: AsyncSession, printer_id: uuid.UUID) -> None:
    printer = (
        await session.exec(
            select(Printer).where(Printer.id == printer_id).with_for_update()
        )
    ).first()
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    await refresh_assignments(session, printer, deleted=True)
    await session.delete(printer)
    await commit(session)
    await notify_dashboard()

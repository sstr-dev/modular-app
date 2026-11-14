import asyncio
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration, CommandInput
from app.modules.agents.service import action_allowed
from app.modules.agents.store import communication_store
from app.modules.printers.agent_config import refresh_assignments
from app.modules.printers.models import (
    FilamentColor,
    FilamentProfile,
    FilamentType,
    Printer,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.printers.schemas import PrinterCreate, PrinterUpdate
from app.modules.printers.wire import PrinterHistory, PrinterHistoryRequest


async def notify_dashboard() -> None:
    with suppress(RedisError, OSError):
        async with communication_store() as store:
            await store.notify_dashboard()


async def list_printers(
    session: AsyncSession,
    skip: int,
    limit: int,
    group: str | None,
    active: bool | None = None,
) -> dict:
    query = select(Printer)
    if group is not None:
        query = query.where(Printer.group == group)
    if active is not None:
        query = query.where(Printer.is_active == active)
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (
        await session.exec(
            query.order_by(Printer.name, Printer.id).offset(skip).limit(limit)
        )
    ).all()
    return {"data": rows, "count": count}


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

            def merge(old, patch):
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


CONTROL_ACTIONS = ("pause", "resume", "cancel")
MOTION_ACTIONS = ("home", "temperature", "speed")
# Commands each provider's agent module implements; topics are <provider>.<action>.
PROVIDER_ACTIONS = {
    "moonraker": {"history", "print_file", *CONTROL_ACTIONS, *MOTION_ACTIONS},
    "octoprint": {"print_file", *CONTROL_ACTIONS, *MOTION_ACTIONS},
    "prusalink": {"print_file", *CONTROL_ACTIONS},
}


async def command_target(
    session: AsyncSession, printer_id: uuid.UUID, action: str, purpose: str
):
    """Resolve the single agent instance allowed to run `action` for a printer."""
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    if action not in PROVIDER_ACTIONS.get(printer.provider, ()):
        raise DomainError(
            status_code=409, detail=f"This provider does not support {purpose} yet"
        )
    topic = f"{printer.provider}.{action}"
    candidates = []
    for agent in (await session.exec(select(Agent).where(Agent.enabled == True))).all():  # noqa: E712
        for instance in AgentConfiguration.model_validate(
            agent.configuration
        ).module_instances():
            if instance.plugin == printer.provider and instance.config.get(
                "printer_id"
            ) == str(printer.id):
                candidates.append((agent, instance))
    if len(candidates) != 1:
        raise DomainError(
            status_code=409,
            detail=f"{purpose[:1].upper()}{purpose[1:]} requires exactly one enabled printer agent assignment",
        )
    agent, instance = candidates[0]
    if agent.applied_revision != agent.config_revision:
        raise DomainError(
            status_code=409, detail="Agent configuration is not applied yet"
        )
    if not action_allowed(agent, topic, instance.id):
        raise DomainError(
            status_code=409,
            detail=f"Enable {topic} in the agent instance allowed_actions",
        )
    if topic not in agent.capabilities.get(printer.provider, []):
        raise DomainError(
            status_code=409, detail=f"Update the agent to support {purpose}"
        )
    return printer, agent, instance


async def history_target(session: AsyncSession, printer_id: uuid.UUID):
    return await command_target(session, printer_id, "history", "job history")


def _target_key(printer, agent, instance) -> tuple:
    return (
        printer.version,
        agent.id,
        agent.session_id,
        agent.config_revision,
        instance.id,
    )


async def run_command(
    factory,
    printer_id: uuid.UUID,
    action: str,
    payload: dict,
    purpose: str,
    failure: str,
    timeout: int = 8,
) -> tuple[dict | None, tuple]:
    """Queue `<provider>.<action>` on the printer's agent and wait for the result."""
    async with factory() as session:
        resolved = await command_target(session, printer_id, action, purpose)
        printer = resolved[0]
        target = _target_key(*resolved)
        topic = f"{printer.provider}.{action}"
        agent = await session.get(Agent, target[1])
        device_id = target[4]
    result = await agent_call(
        agent,
        device_id,
        topic,
        payload,
        purpose,
        failure,
        timeout,
        offline="Printer agent is offline",
    )
    return result, target


async def agent_call(
    agent: Agent,
    device_id: uuid.UUID | None,
    topic: str,
    payload: dict,
    purpose: str,
    failure: str,
    timeout: int = 8,
    offline: str = "Agent is offline",
) -> dict | None:
    """Queue a command for a connected agent and wait for its result."""
    async with communication_store() as store:
        presence = (await store.presence([agent.id]))[0]
        try:
            seen = datetime.fromisoformat(presence["at"]) if presence else None
            fresh = (
                seen is not None
                and 0
                <= (get_datetime_utc().astimezone(UTC) - seen).total_seconds()
                < 60
            )
        except KeyError, TypeError, ValueError:
            fresh = False
        if not fresh or presence.get("session_id") != str(agent.session_id):
            raise DomainError(status_code=503, detail=offline)
        command = CommandInput(
            topic=topic, device_id=device_id, payload=payload, expires_in=timeout
        )
        await store.enqueue(agent.id, command, agent.credential_hash)
        try:
            async with asyncio.timeout(timeout):
                while True:
                    row = await store.commands(
                        agent.id,
                        lambda records, _now: records.get(str(command.id), {}).get(
                            "record"
                        ),
                    )
                    if row and row["state"] == "succeeded":
                        break
                    if row and row["state"] not in {"queued", "sent"}:
                        raise DomainError(status_code=503, detail=failure)
                    await asyncio.sleep(0.2)
        except TimeoutError:
            raise DomainError(
                status_code=504,
                detail=f"{purpose[:1].upper()}{purpose[1:]} request timed out; retry",
            ) from None
    return row.get("result")


async def load_history(
    factory, printer_id: uuid.UUID, request: PrinterHistoryRequest
) -> PrinterHistory:
    result, target = await run_command(
        factory,
        printer_id,
        "history",
        request.model_dump(mode="json"),
        "job history",
        "Agent could not load history; check the printer connection and Moonraker history component",
    )
    try:
        result = PrinterHistory.model_validate(result)
    except ValidationError:
        raise DomainError(
            status_code=502, detail="Agent returned invalid job history"
        ) from None
    if (
        result.printer_id != str(printer_id)
        or result.printer_version != target[0]
        or result.skip != request.skip
        or result.limit != request.limit
        or len(result.data) > request.limit
    ):
        raise DomainError(
            status_code=502, detail="Agent returned history for a different request"
        )
    async with factory() as session:
        if target != _target_key(*await history_target(session, printer_id)):
            raise DomainError(
                status_code=409, detail="Printer assignment changed; reload history"
            )
    return result


async def send_control(
    factory, printer_id: uuid.UUID, action: str, actor: str | None
) -> None:
    """Pause, resume or cancel the current print through the printer's agent."""
    if action not in CONTROL_ACTIONS:
        raise DomainError(status_code=422, detail="Unsupported printer action")
    await run_command(
        factory,
        printer_id,
        action,
        {},
        "printer control",
        f"Printer rejected {action}; check its state and connection",
        timeout=15,
    )
    async with factory() as session:
        await record_operation(
            session, await get_printer(session, printer_id), "command", actor, action
        )


async def send_motion(
    factory,
    printer_id: uuid.UUID,
    action: str,
    payload: dict,
    note: str,
    actor: str | None,
) -> None:
    """Home, set a heater target or the speed factor through the agent.

    Homing is refused while a print is open or the printer reports printing.
    """
    if action not in MOTION_ACTIONS:
        raise DomainError(status_code=422, detail="Unsupported printer action")
    if action == "home":
        from app.modules.printers.energy import printing

        async with factory() as session:
            if await printing(session, await get_printer(session, printer_id)):
                raise DomainError(
                    status_code=409, detail="Homing is not possible while printing"
                )
    await run_command(
        factory,
        printer_id,
        action,
        payload,
        "printer control",
        f"Printer rejected {action}; check its state and connection",
        timeout=15,
    )
    async with factory() as session:
        await record_operation(
            session, await get_printer(session, printer_id), "command", actor, note
        )


# Operational state and log -------------------------------------------------

OPERATIONS = {
    "decommission": ("printers.decommissioned", {"is_active": False, "is_held": False}),
    "recommission": ("printers.recommissioned", {"is_active": True, "is_held": False}),
    "hold": ("printers.held", {"is_held": True}),
    "release": ("printers.released", {"is_held": False}),
}
LOG_EVENTS = {
    **{action: event for action, (event, _) in OPERATIONS.items()},
    "note": "printers.note_added",
    "command": "printers.command_sent",
    "material": "printers.material_changed",
    "power_off": "printers.powered_off",
}


async def record_operation(
    session: AsyncSession,
    printer: Printer,
    kind: str,
    actor: str | None,
    note: str | None,
) -> PrinterLogEntry:
    """Persist a log entry, commit, then publish its domain event."""
    entry = PrinterLogEntry(
        printer_id=printer.id, kind=kind, note=note or "", actor=actor
    )
    session.add(entry)
    await commit(session)
    await session.refresh(entry)
    await domain_events.publish(
        session,
        LOG_EVENTS[kind],
        domain_events.PrinterOperation(
            printer_id=printer.id,
            printer_name=printer.name,
            group=printer.group,
            action=kind,
            actor=actor,
            note=note or None,
        ),
        caller="printers",
    )
    return entry


async def change_operation(
    session: AsyncSession,
    printer_id: uuid.UUID,
    action: str,
    actor: str | None,
    note: str | None,
) -> Printer:
    """Decommission, recommission, hold or release without bumping the version."""
    printer = await get_printer(session, printer_id)
    _, values = OPERATIONS[action]
    if action == "decommission" and not printer.is_active:
        raise DomainError(status_code=409, detail="Printer is already decommissioned")
    if action == "recommission" and printer.is_active:
        raise DomainError(status_code=409, detail="Printer is already active")
    if action in {"hold", "release"} and not printer.is_active:
        raise DomainError(status_code=409, detail="Printer is decommissioned")
    if action == "hold" and printer.is_held:
        raise DomainError(status_code=409, detail="Printer is already held")
    if action == "release" and not printer.is_held:
        raise DomainError(status_code=409, detail="Printer is not held")
    for name, value in values.items():
        setattr(printer, name, value)
    if action == "decommission":
        printer.decommissioned_at = get_datetime_utc()
        printer.decommission_note = note or None
    elif action == "recommission":
        printer.decommissioned_at = None
        printer.decommission_note = None
    session.add(printer)
    await record_operation(session, printer, action, actor, note)
    await session.refresh(printer)
    await notify_dashboard()
    return printer


async def add_note(
    session: AsyncSession, printer_id: uuid.UUID, note: str, actor: str | None
) -> PrinterLogEntry:
    printer = await get_printer(session, printer_id)
    return await record_operation(session, printer, "note", actor, note)


async def _page(session: AsyncSession, query, order, skip: int, limit: int) -> dict:
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (await session.exec(query.order_by(*order).offset(skip).limit(limit))).all()
    return {"data": rows, "count": count}


async def list_print_jobs(
    session: AsyncSession, printer_id: uuid.UUID, skip: int, limit: int
) -> dict:
    await get_printer(session, printer_id)
    query = select(PrintJob).where(PrintJob.printer_id == printer_id)
    return await _page(
        session,
        query,
        (col(PrintJob.started_at).desc(), col(PrintJob.id)),
        skip,
        limit,
    )


async def filtered_jobs(
    session: AsyncSession,
    *,
    printer_id: uuid.UUID | None = None,
    group: str | None = None,
    state: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[tuple[PrintJob, str]]:
    """Recorded prints with their printer name, newest first."""
    query = select(PrintJob, Printer.name).join(
        Printer, col(Printer.id) == col(PrintJob.printer_id)
    )
    if printer_id is not None:
        query = query.where(PrintJob.printer_id == printer_id)
    if group:
        query = query.where(Printer.group == group)
    if state:
        query = query.where(PrintJob.state == state)
    if search:
        query = query.where(func.lower(PrintJob.filename).like(f"%{search.lower()}%"))
    if since is not None:
        query = query.where(col(PrintJob.started_at) >= since)
    if until is not None:
        query = query.where(col(PrintJob.started_at) < until)
    return list(
        (
            await session.exec(
                query.order_by(col(PrintJob.started_at).desc(), col(PrintJob.id))
            )
        ).all()
    )


async def list_all_jobs(
    session: AsyncSession,
    skip: int,
    limit: int,
    *,
    printer_id: uuid.UUID | None = None,
    group: str | None = None,
    state: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict:
    """Recorded prints of all printers, newest first, with totals of the filter.

    Totals cover every matching print (not only the page); costs and energy
    come from the stored cost snapshots.
    """
    rows = await filtered_jobs(
        session,
        printer_id=printer_id,
        group=group,
        state=state,
        search=search,
        since=since,
        until=until,
    )
    totals: dict = {
        "prints": len(rows),
        "completed": 0,
        "failed": 0,
        "hours": 0.0,
        "material_g": 0.0,
        "energy_kwh": 0.0,
        "cost": 0.0,
        "currency": None,
        "without_cost": 0,
    }
    for job, _name in rows:
        if job.state == "completed":
            totals["completed"] += 1
        elif job.state in {"failed", "interrupted"}:
            totals["failed"] += 1
        totals["hours"] += (job.print_duration or 0) / 3600
        cost = job.cost or {}
        if not isinstance(cost.get("total"), int | float):
            totals["without_cost"] += 1
            continue
        totals["cost"] += cost["total"]
        totals["material_g"] += cost.get("material_g") or 0
        totals["energy_kwh"] += cost.get("energy_kwh") or 0
        totals["currency"] = totals["currency"] or cost.get("currency")
    for key in ("hours", "material_g", "energy_kwh", "cost"):
        totals[key] = round(totals[key], 4)
    page = rows[skip : skip + limit]
    return {
        "data": [{**job.model_dump(), "printer_name": name} for job, name in page],
        "count": len(rows),
        "totals": totals,
    }


async def list_log(
    session: AsyncSession, printer_id: uuid.UUID, skip: int, limit: int
) -> dict:
    await get_printer(session, printer_id)
    query = select(PrinterLogEntry).where(PrinterLogEntry.printer_id == printer_id)
    return await _page(
        session,
        query,
        (col(PrinterLogEntry.created_at).desc(), col(PrinterLogEntry.id)),
        skip,
        limit,
    )


# Filament library -----------------------------------------------------------


async def filament_library(session: AsyncSession) -> dict:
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


async def delete_filament(session: AsyncSession, model, item_id: uuid.UUID) -> None:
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

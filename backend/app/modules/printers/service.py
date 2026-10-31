import asyncio
import uuid
from contextlib import suppress
from datetime import UTC, datetime

from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration, CommandInput
from app.modules.agents.service import action_allowed
from app.modules.agents.store import communication_store
from app.modules.printers.agent_config import refresh_assignments
from app.modules.printers.models import Printer
from app.modules.printers.schemas import PrinterCreate, PrinterUpdate
from app.modules.printers.wire import PrinterHistory, PrinterHistoryRequest


async def notify_dashboard() -> None:
    with suppress(RedisError, OSError):
        async with communication_store() as store:
            await store.notify_dashboard()


async def list_printers(
    session: AsyncSession, skip: int, limit: int, group: str | None
) -> dict:
    query = select(Printer)
    if group is not None:
        query = query.where(Printer.group == group)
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


async def history_target(session: AsyncSession, printer_id: uuid.UUID):
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    if printer.provider != "moonraker":
        raise DomainError(
            status_code=409, detail="This provider does not support job history yet"
        )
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
            detail="Job history requires exactly one enabled printer agent assignment",
        )
    agent, instance = candidates[0]
    if agent.applied_revision != agent.config_revision:
        raise DomainError(
            status_code=409, detail="Agent configuration is not applied yet"
        )
    if not action_allowed(agent, "moonraker.history", instance.id):
        raise DomainError(
            status_code=409,
            detail="Enable moonraker.history in the agent instance allowed_actions",
        )
    if "moonraker.history" not in agent.capabilities.get("moonraker", []):
        raise DomainError(
            status_code=409, detail="Update the agent to support job history"
        )
    return printer, agent, instance


async def load_history(
    factory, printer_id: uuid.UUID, request: PrinterHistoryRequest
) -> PrinterHistory:
    async with factory() as session:
        printer, agent, instance = await history_target(session, printer_id)
        target = (
            printer.version,
            agent.id,
            agent.session_id,
            agent.config_revision,
            instance.id,
        )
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
            raise DomainError(status_code=503, detail="Printer agent is offline")
        command = CommandInput(
            topic="moonraker.history",
            device_id=instance.id,
            payload=request.model_dump(mode="json"),
            expires_in=8,
        )
        await store.enqueue(agent.id, command, agent.credential_hash)
        try:
            async with asyncio.timeout(8):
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
                        raise DomainError(
                            status_code=503,
                            detail="Agent could not load history; check the printer connection and Moonraker history component",
                        )
                    await asyncio.sleep(0.2)
        except TimeoutError:
            raise DomainError(
                status_code=504, detail="Job history request timed out; retry"
            ) from None
    try:
        result = PrinterHistory.model_validate(row["result"])
    except ValidationError, KeyError:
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
        printer, agent, instance = await history_target(session, printer_id)
        if target != (
            printer.version,
            agent.id,
            agent.session_id,
            agent.config_revision,
            instance.id,
        ):
            raise DomainError(
                status_code=409, detail="Printer assignment changed; reload history"
            )
    return result

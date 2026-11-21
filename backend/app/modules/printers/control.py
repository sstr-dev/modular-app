"""Commands to a printer's agent: resolve the agent, queue, wait for results.

Print control (pause/resume/cancel), motion (home, temperatures, speed) and
the printer's own job history all run as `<provider>.<action>` commands.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import SessionFactory
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.agents.schemas import (
    AgentConfiguration,
    CommandInput,
    PluginInstance,
)
from app.modules.agents.service import action_allowed
from app.modules.agents.store import communication_store
from app.modules.printers.models import Printer
from app.modules.printers.printer_log import record_operation
from app.modules.printers.service import get_printer
from app.modules.printers.wire import PrinterHistory, PrinterHistoryRequest

CONTROL_ACTIONS = ("pause", "resume", "cancel")
MOTION_ACTIONS = ("home", "temperature", "speed")
# Commands each provider's agent module implements; topics are <provider>.<action>.
PROVIDER_ACTIONS = {
    "moonraker": {"history", "print_file", *CONTROL_ACTIONS, *MOTION_ACTIONS},
    "octoprint": {"print_file", *CONTROL_ACTIONS, *MOTION_ACTIONS},
    "prusalink": {"print_file", *CONTROL_ACTIONS},
}


# printer version, agent id, agent session, configuration revision, instance id
type TargetKey = tuple[int, uuid.UUID, uuid.UUID | None, int, uuid.UUID]


async def command_target(
    session: AsyncSession, printer_id: uuid.UUID, action: str, purpose: str
) -> tuple[Printer, Agent, PluginInstance]:
    """Resolve the single agent instance allowed to run `action` for a printer."""
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="Printer not found")
    if action not in PROVIDER_ACTIONS.get(printer.provider, ()):
        raise DomainError(
            status_code=409, detail=f"This provider does not support {purpose} yet"
        )
    topic = f"{printer.provider}.{action}"
    candidates: list[tuple[Agent, PluginInstance]] = []
    for agent in (
        await session.exec(select(Agent).where(col(Agent.enabled).is_(True)))
    ).all():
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


async def history_target(
    session: AsyncSession, printer_id: uuid.UUID
) -> tuple[Printer, Agent, PluginInstance]:
    return await command_target(session, printer_id, "history", "job history")


def _target_key(printer: Printer, agent: Agent, instance: PluginInstance) -> TargetKey:
    return (
        printer.version,
        agent.id,
        agent.session_id,
        agent.config_revision,
        instance.id,
    )


async def run_command(
    factory: SessionFactory,
    printer_id: uuid.UUID,
    action: str,
    payload: dict[str, Any],
    purpose: str,
    failure: str,
    timeout: int = 8,
) -> tuple[dict[str, Any] | None, TargetKey]:
    """Queue `<provider>.<action>` on the printer's agent and wait for the result."""
    async with factory() as session:
        resolved = await command_target(session, printer_id, action, purpose)
        printer = resolved[0]
        target = _target_key(*resolved)
        topic = f"{printer.provider}.{action}"
        agent = resolved[1]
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
    payload: dict[str, Any],
    purpose: str,
    failure: str,
    timeout: int = 8,
    offline: str = "Agent is offline",
) -> dict[str, Any] | None:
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
        if (
            not fresh
            or presence is None
            or presence.get("session_id") != str(agent.session_id)
        ):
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
    result: dict[str, Any] | None = row.get("result")
    return result


async def load_history(
    factory: SessionFactory, printer_id: uuid.UUID, request: PrinterHistoryRequest
) -> PrinterHistory:
    raw, target = await run_command(
        factory,
        printer_id,
        "history",
        request.model_dump(mode="json"),
        "job history",
        "Agent could not load history; check the printer connection and Moonraker history component",
    )
    try:
        result = PrinterHistory.model_validate(raw)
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
    factory: SessionFactory, printer_id: uuid.UUID, action: str, actor: str | None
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
    factory: SessionFactory,
    printer_id: uuid.UUID,
    action: str,
    payload: dict[str, Any],
    note: str,
    actor: str | None,
) -> None:
    """Home, set a heater target or the speed factor through the agent.

    Homing is refused while a print is open or the printer reports printing.
    """
    if action not in MOTION_ACTIONS:
        raise DomainError(status_code=422, detail="Unsupported printer action")
    if action == "home":
        from app.modules.printers.power.live import printing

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

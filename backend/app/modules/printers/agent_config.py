"""Resolve printer references without exposing credentials in admin configuration."""

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration, AgentMessage
from app.modules.printers.models import Printer
from app.modules.printers.wire import (
    PrinterConnection,
    PrinterIdentity,
    PrinterMessage,
    PrinterState,
)

MANAGED = {"printer_version", "provider_variant", "provider_parms"}


async def configuration(
    session: AsyncSession,
    source: AgentConfiguration,
    *,
    resolved: bool = False,
    lock: bool = False,
) -> AgentConfiguration:
    config = source.model_copy(deep=True)
    seen: set[uuid.UUID] = set()
    for instance in sorted(
        config.instances, key=lambda item: str(item.config.get("printer_id", ""))
    ):
        if "printer_id" not in instance.config:
            continue
        try:
            printer_id = uuid.UUID(str(instance.config["printer_id"]))
        except ValueError:
            raise DomainError(
                status_code=422, detail="Invalid printer reference"
            ) from None
        if printer_id in seen:
            raise DomainError(status_code=422, detail="Printer assigned more than once")
        seen.add(printer_id)
        printer = (
            (
                await session.exec(
                    select(Printer).where(Printer.id == printer_id).with_for_update()
                )
            ).first()
            if lock
            else await session.get(Printer, printer_id)
        )
        if printer is None:
            raise DomainError(status_code=422, detail="Assigned printer does not exist")
        if instance.plugin != printer.provider:
            raise DomainError(
                status_code=422, detail="Printer provider must match instance plugin"
            )
        instance.name = printer.name
        instance.config = {
            key: value for key, value in instance.config.items() if key not in MANAGED
        }
        instance.config["printer_id"] = str(printer.id)
        if resolved:
            instance.config.update(
                printer_version=printer.version,
                provider_variant=printer.provider_variant,
                provider_parms=printer.provider_parms,
            )
    try:
        return AgentConfiguration.model_validate(config.model_dump(mode="json"))
    except ValidationError:
        raise DomainError(
            status_code=422, detail="Resolved agent configuration exceeds limits"
        ) from None


async def refresh_assignments(
    session: AsyncSession, printer: Printer, *, deleted: bool = False
) -> None:
    """Caller commits printer changes and affected agent revisions together."""
    agents = (
        await session.exec(select(Agent).order_by(col(Agent.id)).with_for_update())
    ).all()
    for agent in agents:
        config = AgentConfiguration.model_validate(agent.configuration)
        assigned = [
            item
            for item in config.instances
            if item.config.get("printer_id") == str(printer.id)
        ]
        if not assigned:
            continue
        if deleted:
            config.instances = [
                item for item in config.instances if item not in assigned
            ]
        else:
            for instance in assigned:
                if instance.plugin != printer.provider:
                    instance.plugin = printer.provider
                    instance.allowed_actions = []
                instance.name = printer.name
            await configuration(session, config, resolved=True)
            config = await configuration(session, config)
        result = await session.exec(
            update(Agent)
            .where(
                col(Agent.id) == agent.id,
                col(Agent.config_revision) == agent.config_revision,
            )
            .values(
                configuration=config.model_dump(mode="json"),
                config_revision=agent.config_revision + 1,
                config_error=None,
            )
        )
        if result.rowcount != 1:
            raise DomainError(
                status_code=409,
                detail="Agent configuration changed; retry printer update",
            )


class PrinterReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    printer_id: str
    printer_version: int = Field(ge=1)
    observed_at: str
    detected_name: str | None = Field(default=None, max_length=256)
    detected_model: str | None = Field(default=None, max_length=256)
    detected_version: str | None = Field(default=None, max_length=256)


async def validate_standard_report(
    session: AsyncSession, agent_id: uuid.UUID, message: AgentMessage
) -> PrinterIdentity | PrinterState | PrinterConnection | None:
    """Validate the common contract and ownership before accepting driver data."""
    try:
        if message.payload.get("schema_version") != 1:
            return None
        report = PrinterMessage.validate_python(message.payload)
        if datetime.fromisoformat(report.observed_at) > get_datetime_utc():
            return None
    except ValidationError, ValueError, TypeError:
        return None
    agent = (
        await session.exec(
            select(Agent)
            .where(Agent.id == agent_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if (
        agent is None
        or not agent.enabled
        or agent.applied_revision != agent.config_revision
    ):
        return None
    printer = await session.get(Printer, uuid.UUID(report.printer_id))
    if printer is None or printer.version != report.printer_version:
        return None
    suffix = {"identity": "info", "state": "status", "connection": "connection"}[
        report.kind
    ]
    assigned = AgentConfiguration.model_validate(agent.configuration).module_instances()
    if not any(
        item.id == message.device_id
        and item.plugin == printer.provider
        and item.config.get("printer_id") == report.printer_id
        and message.topic == f"{item.plugin}.{suffix}"
        for item in assigned
    ):
        return None
    return report


async def accept_report(
    session: AsyncSession, agent_id: uuid.UUID, message: AgentMessage
) -> bool:
    """Only current assignments may update detected fields; old reports cannot revert them."""
    standard = "schema_version" in message.payload
    payload = message.payload
    if standard:
        wire = await validate_standard_report(session, agent_id, message)
        if not isinstance(wire, PrinterIdentity):
            return False
        payload = {
            name: getattr(wire, name)
            for name in ("printer_id", "printer_version", "observed_at")
        }
        for source, target in (
            ("name", "detected_name"),
            ("model", "detected_model"),
            ("firmware_version", "detected_version"),
        ):
            if source in wire.model_fields_set:
                payload[target] = getattr(wire, source)
    try:
        report = PrinterReport.model_validate(payload)
        printer_id = uuid.UUID(report.printer_id)
        observed_at = datetime.fromisoformat(report.observed_at)
        if observed_at.tzinfo is None or observed_at > get_datetime_utc():
            return False
    except ValidationError, ValueError, TypeError:
        return False
    agent = (
        await session.exec(
            select(Agent)
            .where(Agent.id == agent_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if (
        agent is None
        or not agent.enabled
        or agent.applied_revision != agent.config_revision
    ):
        return False
    assigned = AgentConfiguration.model_validate(agent.configuration).module_instances()
    if not any(
        item.id == message.device_id
        and (standard or item.plugin == "moonraker")
        and item.config.get("printer_id") == str(printer_id)
        for item in assigned
    ):
        return False
    printer = await session.get(Printer, printer_id)
    if printer is None or printer.version != report.printer_version:
        return False
    if printer.detected_at and printer.detected_at.replace(tzinfo=UTC) >= observed_at:
        return True
    values = report.model_dump(
        include={"detected_name", "detected_model", "detected_version"},
        exclude_unset=True,
    )
    if not values:
        return False
    await session.exec(
        update(Printer)
        .where(
            col(Printer.id) == printer_id,
            col(Printer.version) == report.printer_version,
            (col(Printer.detected_at).is_(None))
            | (col(Printer.detected_at) < observed_at),
        )
        .values(**values, detected_at=observed_at)
        # SQLite returns naive datetimes: evaluate the timestamp guard in SQL,
        # not against the ORM identity map's Python values.
        .execution_options(synchronize_session="fetch")
    )
    return True

import hashlib
import re
import secrets
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import ColumnElement, update
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.agents.schemas import (
    AgentConfiguration,
    AgentMessage,
    CommandInput,
    ConfigUpdate,
)
from app.modules.agents.store import AgentStore, communication_store
from app.modules.audit import service as audit_service
from app.modules.printers import agent_config

VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$")


def reported_version(payload: Mapping[str, object]) -> str | None:
    """Agent version from a hello payload; None when missing or malformed."""
    value = payload.get("agent_version")
    if isinstance(value, str) and VERSION_PATTERN.fullmatch(value):
        return value
    return None


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def get_agent(session: AsyncSession, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None:
        raise DomainError(status_code=404, detail="Agent not found")
    return agent


async def create_agent(
    session: AsyncSession, name: str, actor: str, agent_type: str = "generic"
) -> Agent:
    agent = Agent(
        name=name,
        agent_type=agent_type,
        configuration=AgentConfiguration().model_dump(mode="json"),
    )
    session.add(agent)
    await audit_service.write_audit_log(
        session, actor, "agent.create", message=str(agent.id)
    )
    return agent


async def enrollment(
    session: AsyncSession, agent_id: uuid.UUID, actor: str
) -> dict[str, Any]:
    await get_agent(session, agent_id)
    token = secrets.token_urlsafe(48)
    expires = get_datetime_utc() + timedelta(minutes=10)
    await session.exec(
        update(Agent)
        .where(col(Agent.id) == agent_id)
        .values(
            enrollment_hash=digest(token),
            enrollment_expires_at=expires,
            credential_hash=None,
            access_hash=None,
            access_expires_at=None,
            session_id=None,
        )
    )
    await cancel_queued_commands(session, agent_id)
    await audit_service.write_audit_log(
        session, actor, "agent.enrollment", message=str(agent_id)
    )
    return {"agent_id": agent_id, "enrollment_token": token, "expires_at": expires}


async def enroll(
    session: AsyncSession, agent_id: uuid.UUID, token: str
) -> dict[str, Any]:
    credential = secrets.token_urlsafe(48)
    result = await session.exec(
        update(Agent)
        .where(
            col(Agent.id) == agent_id,
            col(Agent.enabled).is_(True),
            col(Agent.enrollment_hash) == digest(token),
            col(Agent.enrollment_expires_at) > get_datetime_utc(),
        )
        .values(
            enrollment_hash=None,
            enrollment_expires_at=None,
            credential_hash=digest(credential),
        )
    )
    if result.rowcount != 1:
        await session.rollback()
        raise DomainError(status_code=401, detail="Invalid or expired enrollment")
    await session.commit()
    return {"agent_id": agent_id, "credential": credential}


async def issue_token(
    session: AsyncSession, agent_id: uuid.UUID, credential: str
) -> dict[str, Any]:
    token = secrets.token_urlsafe(48)
    result = await session.exec(
        update(Agent)
        .where(
            col(Agent.id) == agent_id,
            col(Agent.enabled).is_(True),
            col(Agent.credential_hash) == digest(credential),
        )
        .values(
            access_hash=digest(token),
            access_expires_at=get_datetime_utc() + timedelta(minutes=15),
            session_id=None,
        )
    )
    if result.rowcount != 1:
        await session.rollback()
        raise DomainError(status_code=401, detail="Invalid agent credentials")
    await session.commit()
    return {"access_token": f"{agent_id}.{token}"}


def unsupported_actions(agent: Agent, configuration: AgentConfiguration) -> list[str]:
    """Instance actions the connected agent did not advertise.

    The agent rejects a whole configuration with unknown actions, which would stop
    every module on it. Unknown before the first connection, so not checked then.
    """
    if not agent.capabilities:
        return []
    result: set[str] = set()
    for instance in configuration.module_instances():
        advertised = agent.capabilities.get(instance.plugin, [])
        result.update(
            action for action in instance.allowed_actions if action not in advertised
        )
    return sorted(result)


async def update_config(
    session: AsyncSession, agent_id: uuid.UUID, body: ConfigUpdate, actor: str
) -> Agent:
    agent = await get_agent(session, agent_id)
    unsupported = unsupported_actions(agent, body.configuration)
    if unsupported:
        raise DomainError(
            status_code=422,
            detail="The agent does not support "
            + ", ".join(unsupported)
            + "; update the agent first",
        )
    await agent_config.configuration(
        session, body.configuration, resolved=True, lock=True
    )
    configuration = await agent_config.configuration(session, body.configuration)
    result = await session.exec(
        update(Agent)
        .where(
            col(Agent.id) == agent_id,
            col(Agent.config_revision) == body.revision,
        )
        .values(
            configuration=configuration.model_dump(mode="json"),
            config_revision=body.revision + 1,
            config_error=None,
        )
    )
    if result.rowcount != 1:
        await session.rollback()
        raise DomainError(status_code=409, detail="Configuration revision conflict")
    await audit_service.write_audit_log(
        session, actor, "agent.config", message=str(agent_id)
    )
    session.expire_all()
    agent = await get_agent(session, agent_id)
    await domain_events.publish(
        session,
        "agents.config_updated",
        domain_events.AgentConfigUpdated(
            agent_id=agent.id,
            agent_type=agent.agent_type,
            revision=agent.config_revision,
        ),
        caller="agents",
    )
    return agent


def access_filter(agent_id: uuid.UUID, token: str) -> tuple[ColumnElement[bool], ...]:
    return (
        col(Agent.id) == agent_id,
        col(Agent.enabled).is_(True),
        col(Agent.access_hash) == digest(token),
        col(Agent.access_expires_at) > get_datetime_utc(),
    )


async def set_enabled(
    session: AsyncSession,
    agent_id: uuid.UUID,
    enabled: bool | None,
    actor: str,
    name: str | None = None,
    agent_type: str | None = None,
) -> Agent:
    await get_agent(session, agent_id)
    values: dict[str, Any] = {}
    if enabled is not None:
        values["enabled"] = enabled
    if name is not None:
        values["name"] = name
    if agent_type is not None:
        values["agent_type"] = agent_type
    if enabled is False:
        values.update(
            access_hash=None,
            access_expires_at=None,
            session_id=None,
            enrollment_hash=None,
            enrollment_expires_at=None,
        )
    await session.exec(update(Agent).where(col(Agent.id) == agent_id).values(**values))
    if enabled is False:
        await cancel_queued_commands(session, agent_id)
    await audit_service.write_audit_log(
        session, actor, "agent.update", message=str(agent_id)
    )
    session.expire_all()
    return await get_agent(session, agent_id)


def action_allowed(agent: Agent, topic: str, device_id: uuid.UUID | None) -> bool:
    config = AgentConfiguration.model_validate(agent.configuration)
    if device_id is None:
        return topic in config.allowed_actions
    return any(
        device.id == device_id
        and topic in device.allowed_actions
        and topic.startswith(device.plugin + ".")
        for device in config.module_instances()
    )


async def queue_command(
    session: AsyncSession, agent_id: uuid.UUID, body: CommandInput, _actor: str
) -> dict[str, Any]:
    agent = await get_agent(session, agent_id)
    if (
        not agent.enabled
        or agent.applied_revision != agent.config_revision
        or not action_allowed(agent, body.topic, body.device_id)
    ):
        raise DomainError(
            status_code=409,
            detail="Action not permitted by applied agent configuration",
        )
    async with communication_store() as store:
        return await store.enqueue(agent_id, body, agent.credential_hash)


async def accept_data(
    session: AsyncSession,
    agent: Agent,
    message: AgentMessage,
    store: AgentStore,
    session_id: uuid.UUID,
) -> bool:
    if message.type == "command.result":
        accepted = await store.complete(agent.id, message, session_id)
        if accepted:
            await received_event(session, agent, message)
        return accepted
    if message.topic is None:
        return False
    if message.device_id is not None:
        assigned = AgentConfiguration.model_validate(
            agent.configuration
        ).module_instances()
        if not any(
            device.id == message.device_id
            and message.topic.startswith(device.plugin + ".")
            for device in assigned
        ):
            return False
    standard = message.type == "event" and "schema_version" in message.payload
    identity = message.type == "event" and (
        message.payload.get("kind") == "identity"
        if standard
        else message.topic == "moonraker.info"
    )
    if identity:
        if not await agent_config.accept_report(session, agent.id, message):
            return False
    elif standard and not await agent_config.validate_standard_report(
        session, agent.id, message
    ):
        return False
    accepted = await store.receive(agent.id, session_id, message)
    if not accepted and identity:
        await session.rollback()
    if accepted:
        await received_event(session, agent, message)
    return accepted


async def received_event(
    session: AsyncSession, agent: Agent, message: AgentMessage
) -> None:
    await domain_events.publish(
        session,
        "agents.data_received",
        domain_events.AgentDataReceived(
            agent_id=agent.id,
            agent_type=agent.agent_type,
            message_id=message.id,
            message_type=message.type,
            topic=message.topic,
            instance_id=message.device_id,
            command_id=message.command_id,
            status=message.status,
            payload=message.payload,
        ),
        caller="agents",
    )


async def next_command(
    agent: Agent, store: AgentStore, session_id: uuid.UUID
) -> dict[str, Any] | None:
    if agent.applied_revision != agent.config_revision:
        return None
    return await store.dispatch(
        agent.id,
        agent.credential_hash,
        lambda row: action_allowed(
            agent,
            row["topic"],
            uuid.UUID(row["device_id"]) if row["device_id"] else None,
        ),
        session_id,
    )


async def cancel_queued_commands(_session: AsyncSession, agent_id: uuid.UUID) -> None:
    async with communication_store() as store:
        await store.cancel(agent_id)


async def public_agents(agents: list[Agent]) -> list[dict[str, Any]]:
    try:
        async with communication_store() as store:
            presence = await store.presence([agent.id for agent in agents])
    except RedisError:
        presence = [None] * len(agents)
    result = []
    for agent, seen in zip(agents, presence, strict=True):
        data = agent.model_dump()
        if seen and seen["session_id"] == str(agent.session_id):
            data["last_seen_at"] = datetime.fromisoformat(seen["at"])
        else:
            data["session_id"] = None
        result.append(data)
    return result


async def recent_messages(
    session: AsyncSession, agent_id: uuid.UUID, limit: int
) -> list[dict[str, Any]]:
    await get_agent(session, agent_id)
    async with communication_store() as store:
        return await store.messages(agent_id, limit)

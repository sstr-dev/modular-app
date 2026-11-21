import asyncio
import time
import uuid
from collections.abc import Awaitable
from contextlib import suppress
from datetime import timedelta
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import col, select

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse
from app.modules.agents import service
from app.modules.agents.config import get_settings
from app.modules.agents.models import Agent
from app.modules.agents.schemas import (
    AgentConfiguration,
    AgentCreate,
    AgentMessage,
    AgentPublic,
    AgentUpdate,
    CommandInput,
    ConfigUpdate,
    CredentialInput,
    CredentialPublic,
    EnrollmentInput,
    EnrollmentPublic,
    TokenPublic,
    TransmissionPublic,
)
from app.modules.agents.store import AgentStore, communication_store
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import agent_config
from app.modules.users.models import User

router = APIRouter(
    prefix="/agents",
    tags=["agents"],
    responses={
        401: {"model": ErrorResponse, "description": "Invalid or expired credentials"},
        403: {"model": ErrorResponse, "description": "Superuser access required"},
        404: {"model": ErrorResponse, "description": "Agent not found"},
        409: {"model": ErrorResponse, "description": "Configuration revision conflict"},
    },
)
Admin = Annotated[User, Depends(get_current_active_superuser)]
admin = [Depends(get_current_active_superuser)]


async def store_call[T](awaitable: Awaitable[T]) -> T:
    """Agent store outages as 503; domain errors go to the global handler."""
    try:
        return await awaitable
    except RedisError as exc:
        raise HTTPException(
            status_code=503, detail="Agent communication store unavailable"
        ) from exc


@router.post("/", response_model=AgentPublic, status_code=201, dependencies=admin)
async def create(body: AgentCreate, session: SessionDep, user: Admin) -> Any:
    """Create an agent identity (superuser only)."""
    return await service.create_agent(session, body.name, user.email, body.agent_type)


@router.get("/", response_model=list[AgentPublic], dependencies=admin)
async def listing(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """List agent identities and configurations (superuser only)."""
    rows = (
        await session.exec(
            select(Agent)
            .order_by(col(Agent.created_at), col(Agent.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return await service.public_agents(list(rows))


@router.post("/enroll", response_model=CredentialPublic)
async def enroll(body: EnrollmentInput, session: SessionDep, response: Response) -> Any:
    """Consume a one-time registration token; return the credential once."""
    response.headers["Cache-Control"] = "no-store"
    return await store_call(
        service.enroll(session, body.agent_id, body.enrollment_token.get_secret_value())
    )


@router.post("/token", response_model=TokenPublic)
async def token(body: CredentialInput, session: SessionDep, response: Response) -> Any:
    """Exchange agent credentials for a 15-minute agent-only token."""
    response.headers["Cache-Control"] = "no-store"
    return await store_call(
        service.issue_token(session, body.agent_id, body.credential.get_secret_value())
    )


@router.get("/{agent_id}", response_model=AgentPublic, dependencies=admin)
async def read(agent_id: uuid.UUID, session: SessionDep) -> Any:
    """Read an agent without credential hashes (superuser only)."""
    agent = await store_call(service.get_agent(session, agent_id))
    return (await service.public_agents([agent]))[0]


@router.post(
    "/{agent_id}/enrollment", response_model=EnrollmentPublic, dependencies=admin
)
async def enrollment(
    agent_id: uuid.UUID, session: SessionDep, user: Admin, response: Response
) -> Any:
    """Issue registration/rotation token and invalidate existing credentials."""
    response.headers["Cache-Control"] = "no-store"
    return await store_call(service.enrollment(session, agent_id, user.email))


@router.patch("/{agent_id}", response_model=AgentPublic, dependencies=admin)
async def patch(
    agent_id: uuid.UUID, body: AgentUpdate, session: SessionDep, user: Admin
) -> Any:
    """Update name, type or enabled status; disabling revokes active access tokens."""
    return await store_call(
        service.set_enabled(
            session, agent_id, body.enabled, user.email, body.name, body.agent_type
        )
    )


@router.put("/{agent_id}/config", response_model=AgentPublic, dependencies=admin)
async def config(
    agent_id: uuid.UUID, body: ConfigUpdate, session: SessionDep, user: Admin
) -> Any:
    """Replace desired configuration using optimistic revision checking."""
    return await store_call(service.update_config(session, agent_id, body, user.email))


@router.get(
    "/{agent_id}/messages", response_model=list[TransmissionPublic], dependencies=admin
)
async def messages(
    agent_id: uuid.UUID,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """Read recent telemetry, events and command outcomes (superuser only)."""
    return await store_call(service.recent_messages(session, agent_id, limit))


@router.post(
    "/{agent_id}/commands",
    response_model=TransmissionPublic,
    status_code=202,
    dependencies=admin,
)
async def command(
    agent_id: uuid.UUID, body: CommandInput, session: SessionDep, user: Admin
) -> Any:
    """Queue an explicitly allowed command; reuse its ID for safe request retries."""
    return await store_call(service.queue_command(session, agent_id, body, user.email))


@router.websocket("/ws")
async def websocket(socket: WebSocket) -> None:
    """Versioned control, telemetry, events and command results, scoped to one agent."""
    try:
        async with communication_store() as store:
            await connection(socket, store)
    except RedisError, DomainError:
        with suppress(WebSocketDisconnect, RuntimeError):
            await socket.close(code=1013)


async def connection(socket: WebSocket, store: AgentStore) -> None:
    try:
        scheme, value = socket.headers.get("authorization", "").split(" ", 1)
        identity, secret = value.split(".", 1)
        agent_id = uuid.UUID(identity)
        if scheme.lower() != "bearer" or not 32 <= len(secret) <= 256:
            raise ValueError("Invalid bearer token")
    except ValueError:
        await socket.close(code=1008)
        return
    factory = socket.app.state.module_session_factory
    session_id = uuid.uuid4()
    async with factory() as session:
        result = await session.exec(
            update(Agent)
            .where(*service.access_filter(agent_id, secret))
            .values(session_id=session_id)
        )
        await session.commit()
        if result.rowcount != 1:
            await socket.close(code=1008)
            return
    sent_revision = 0
    last_message = time.monotonic()
    window_start, message_count = time.monotonic(), 0

    async def send(payload: dict[str, Any]) -> None:
        await asyncio.wait_for(
            socket.send_json(payload), timeout=get_settings().AGENT_SEND_TIMEOUT_SECONDS
        )

    try:
        await store.claim(agent_id, session_id)
        await socket.accept()
        while True:
            async with factory() as session:
                agent = (
                    await session.exec(
                        select(Agent).where(
                            *service.access_filter(agent_id, secret),
                            col(Agent.session_id) == session_id,
                        )
                    )
                ).first()
                if agent is None:
                    await socket.close(code=1008)
                    return
                if time.monotonic() - last_message > 60:
                    await socket.close(code=1001)
                    return
                outgoing = await service.next_command(agent, store, session_id)
                configuration = None
                if agent.config_revision != sent_revision:
                    configuration = await agent_config.configuration(
                        session,
                        AgentConfiguration.model_validate(agent.configuration),
                        resolved=True,
                    )
            if configuration is not None:
                await send(
                    {
                        "version": 1,
                        "id": str(uuid.uuid4()),
                        "type": "config",
                        "revision": agent.config_revision,
                        "configuration": configuration.model_dump(mode="json"),
                    }
                )
                sent_revision = agent.config_revision
            if outgoing:
                await send(outgoing)
                async with factory() as event_session:
                    await domain_events.publish(
                        event_session,
                        "agents.command_sent",
                        domain_events.AgentCommandSent(
                            agent_id=agent.id,
                            agent_type=agent.agent_type,
                            command_id=outgoing["id"],
                            topic=outgoing["topic"],
                            instance_id=outgoing["device_id"],
                        ),
                        caller="agents",
                    )
            try:
                frame = await asyncio.wait_for(
                    socket.receive(), timeout=0.1 if outgoing else 2
                )
            except TimeoutError:
                continue
            if frame["type"] == "websocket.disconnect":
                return
            raw = frame.get("text")
            if raw is None:
                await socket.close(code=1003)
                return
            if len(raw.encode()) > get_settings().AGENT_MAX_MESSAGE_BYTES:
                await socket.close(code=1009)
                return
            if time.monotonic() - window_start >= 10:
                window_start, message_count = time.monotonic(), 0
            message_count += 1
            if message_count > 100:
                await socket.close(code=1008)
                return
            try:
                message = AgentMessage.model_validate_json(raw)
            except ValidationError:
                await socket.close(code=1008)
                return
            last_message = time.monotonic()
            if not await store.touch(agent_id, session_id):
                await socket.close(code=1008)
                return
            values: dict[str, Any] = {}
            conditions = [
                *service.access_filter(agent_id, secret),
                col(Agent.session_id) == session_id,
            ]
            if message.type == "session.refresh":
                values["access_expires_at"] = get_datetime_utc() + timedelta(minutes=15)
            if message.type == "hello":
                values["capabilities"] = message.capabilities
                values["agent_version"] = service.reported_version(message.payload)
            if message.type.startswith("config."):
                if message.revision is None or message.revision > sent_revision:
                    await socket.close(code=1008)
                    return
                conditions.append(col(Agent.config_revision) == message.revision)
                if message.type == "config.applied":
                    values.update(applied_revision=message.revision, config_error=None)
                else:
                    values["config_error"] = "Agent rejected configuration"
            async with factory() as session:
                accepted = True
                if values:
                    result = await session.exec(
                        update(Agent).where(*conditions).values(**values)
                    )
                    accepted = result.rowcount == 1
                if accepted and message.type in {
                    "telemetry",
                    "event",
                    "command.result",
                }:
                    accepted = await service.accept_data(
                        session, agent, message, store, session_id
                    )
                await session.commit()
            if accepted and (message.topic or "").endswith(
                (".status", ".info", ".connection")
            ):
                with suppress(RedisError):
                    await store.notify_dashboard()
            await send(
                {
                    "version": 1,
                    "id": str(uuid.uuid4()),
                    "type": "ack",
                    "reply_to": str(message.id),
                    "accepted": accepted,
                }
            )
    except WebSocketDisconnect, TimeoutError:
        pass
    finally:
        with suppress(RedisError):
            await store.release(agent_id, session_id)
        async with factory() as session:
            await session.exec(
                update(Agent)
                .where(col(Agent.id) == agent_id, col(Agent.session_id) == session_id)
                .values(session_id=None, last_seen_at=get_datetime_utc())
            )
            await session.commit()

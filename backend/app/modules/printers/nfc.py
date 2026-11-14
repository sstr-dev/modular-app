"""NFC readers on agents (module `nfc`): read tags, write filament profiles.

An agent instance with plugin `nfc` and the actions `nfc.read` / `nfc.write`
in its allowed_actions drives a PC/SC reader next to the agent (e.g. an
OMNIKEY 5422 at the workstation). The backend owns the tag format: it decodes
the memory as OpenPrintTag and writes complete tag images; the agent only
writes blocks whose content changes, bound to the UID it read before.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Schema
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration
from app.modules.agents.service import action_allowed
from app.modules.agents.store import communication_store
from app.modules.audit.models import AuditLog
from app.modules.printers import openprinttag as opt
from app.modules.printers.models import FilamentProfile
from app.modules.printers.profile_tags import TagReading, profile_main, read_dump
from app.modules.printers.service import agent_call
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

PLUGIN = "nfc"
READ_TIMEOUT = 20
WRITE_TIMEOUT = 45


class NfcReader(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    instance_id: uuid.UUID
    name: str
    agent_id: uuid.UUID
    agent_name: str
    online: bool
    can_read: bool
    can_write: bool
    # Why the reader cannot be used, if so.
    problem: str | None = None


class NfcTag(Schema):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    uid: str
    reader: str | None = None
    memory_bytes: int
    # Tag image size used when writing (OpenPrintTag capacity).
    capacity: int
    blank: bool
    reading: TagReading | None = None
    # Why the memory is not an OpenPrintTag (when not blank).
    format_error: str | None = None
    written_blocks: list[int] | None = None


class WriteRequest(Schema):
    model_config = ConfigDict(extra="forbid")
    profile_id: uuid.UUID
    # UID read before; the write fails when another tag is on the reader.
    expect_uid: str | None = None
    # Required when the tag already holds data.
    overwrite: bool = False


def _instances(agent: Agent) -> list[Any]:
    try:
        config = AgentConfiguration.model_validate(agent.configuration)
    except ValueError:
        return []
    return [item for item in config.module_instances() if item.plugin == PLUGIN]


def _fresh(presence: dict[str, Any] | None, agent: Agent) -> bool:
    if not presence or presence.get("session_id") != str(agent.session_id):
        return False
    try:
        seen = datetime.fromisoformat(presence["at"])
    except KeyError, TypeError, ValueError:
        return False
    return 0 <= (get_datetime_utc().astimezone(UTC) - seen).total_seconds() < 60


def _problem(agent: Agent, instance: Any, action: str) -> str | None:
    topic = f"{PLUGIN}.{action}"
    if agent.applied_revision != agent.config_revision:
        return "Agent configuration is not applied yet"
    if topic not in agent.capabilities.get(PLUGIN, []):
        return "Update the agent to support NFC"
    if not action_allowed(agent, topic, instance.id):
        return f"Enable {topic} in the agent instance allowed_actions"
    return None


async def list_readers(session: AsyncSession) -> list[NfcReader]:
    agents = (await session.exec(select(Agent).where(Agent.enabled == True))).all()  # noqa: E712
    pairs = [(agent, instance) for agent in agents for instance in _instances(agent)]
    if not pairs:
        return []
    async with communication_store() as store:
        presence = await store.presence([agent.id for agent, _ in pairs])
    result = []
    for (agent, instance), seen in zip(pairs, presence, strict=True):
        online = _fresh(seen, agent)
        read_problem = _problem(agent, instance, "read")
        write_problem = _problem(agent, instance, "write")
        result.append(
            NfcReader(
                instance_id=instance.id,
                name=instance.name or "NFC reader",
                agent_id=agent.id,
                agent_name=agent.name,
                online=online,
                can_read=online and read_problem is None,
                can_write=online and write_problem is None,
                problem=read_problem or (None if online else "Agent is offline"),
            )
        )
    return result


async def _target(session: AsyncSession, instance_id: uuid.UUID, action: str) -> Agent:
    agents = (await session.exec(select(Agent).where(Agent.enabled == True))).all()  # noqa: E712
    for agent in agents:
        for instance in _instances(agent):
            if instance.id == instance_id:
                problem = _problem(agent, instance, action)
                if problem:
                    raise DomainError(status_code=409, detail=problem)
                return agent
    raise DomainError(status_code=404, detail="NFC reader not found")


async def call(
    session: AsyncSession,
    instance_id: uuid.UUID,
    action: str,
    payload: dict[str, Any],
    timeout: int,
) -> dict[str, Any]:
    agent = await _target(session, instance_id, action)
    result = await agent_call(
        agent,
        instance_id,
        f"{PLUGIN}.{action}",
        payload,
        "NFC",
        "The NFC reader did not complete the request",
        timeout,
        offline="The agent of this NFC reader is offline",
    )
    if not isinstance(result, dict):
        raise DomainError(status_code=502, detail="NFC reader returned no data")
    if result.get("error"):
        raise DomainError(status_code=409, detail=str(result["error"]))
    return result


def capacity_for(memory_bytes: int) -> int:
    """Tag image size: memory minus 8 bytes (as the reference tools do), 8-aligned."""
    return max(0, min((memory_bytes - 8) // 8 * 8, 2040))


async def read_tag(session: AsyncSession, instance_id: uuid.UUID) -> NfcTag:
    result = await call(session, instance_id, "read", {}, READ_TIMEOUT)
    try:
        memory = bytes.fromhex(str(result.get("memory", "")))
    except ValueError:
        raise DomainError(
            status_code=502, detail="NFC reader returned invalid data"
        ) from None
    tag = NfcTag(
        uid=str(result.get("uid") or ""),
        reader=result.get("reader") if isinstance(result.get("reader"), str) else None,
        memory_bytes=len(memory),
        capacity=capacity_for(len(memory)),
        blank=not any(memory),
    )
    if not tag.blank:
        try:
            tag.reading = await read_dump(session, memory)
        except opt.TagError as exc:
            tag.format_error = str(exc.detail)
    return tag


async def write_profile(
    session: AsyncSession, instance_id: uuid.UUID, body: WriteRequest, actor: str
) -> NfcTag:
    profile = await session.get(FilamentProfile, body.profile_id)
    if profile is None:
        raise DomainError(status_code=404, detail="Filament profile not found")
    current = await read_tag(session, instance_id)
    if body.expect_uid and current.uid != body.expect_uid.upper():
        raise DomainError(
            status_code=409, detail=f"A different tag is on the reader ({current.uid})"
        )
    if not current.blank and not body.overwrite:
        raise DomainError(
            status_code=409,
            detail="The tag already holds data; confirm to overwrite it",
        )
    if current.capacity < 64:
        raise DomainError(
            status_code=422,
            detail=f"The tag has {current.memory_bytes} bytes; OpenPrintTag needs an "
            "NFC-V tag such as ICODE SLIX2",
        )
    image = opt.encode(profile_main(profile), capacity=current.capacity)
    result = await call(
        session,
        instance_id,
        "write",
        {"data": image.hex(), "start_block": 0, "expect_uid": current.uid},
        WRITE_TIMEOUT,
    )
    session.add(
        AuditLog(
            username=actor,
            action="nfc.tag_written",
            message=f"OpenPrintTag {current.uid}: profile {profile.name}",
        )
    )
    await commit(session)
    written = await read_tag(session, instance_id)
    blocks = result.get("written_blocks")
    written.written_blocks = (
        [block for block in blocks if isinstance(block, int)]
        if isinstance(blocks, list)
        else None
    )
    return written


router = APIRouter(
    prefix="/nfc",
    tags=["nfc"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
        504: {"model": ErrorResponse},
    },
)
Reader = Depends(require_permission("printers:read"))
Operator = Annotated[User, Depends(require_permission("printers:operate"))]


def _http(exc: DomainError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/readers", response_model=list[NfcReader], dependencies=[Reader])
async def readers(session: SessionDep) -> list[NfcReader]:
    """NFC reader instances on agents and whether they can be used."""
    return await list_readers(session)


@router.post("/{instance_id}/read", response_model=NfcTag, dependencies=[Reader])
async def read(instance_id: uuid.UUID, session: SessionDep) -> NfcTag:
    """Read the tag on the reader and decode it as OpenPrintTag."""
    try:
        return await read_tag(session, instance_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{instance_id}/write", response_model=NfcTag)
async def write(
    instance_id: uuid.UUID, body: WriteRequest, session: SessionDep, user: Operator
) -> NfcTag:
    """Write a filament profile as OpenPrintTag to the tag on the reader."""
    try:
        return await write_profile(session, instance_id, body, user.email)
    except DomainError as exc:
        raise _http(exc) from exc

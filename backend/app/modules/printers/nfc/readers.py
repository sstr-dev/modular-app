"""NFC readers on agents and spool stations: read tags, write filament profiles.

An agent instance with plugin `nfc` and the actions `nfc.read` / `nfc.write`
in its allowed_actions drives a PC/SC reader next to the agent (e.g. an
OMNIKEY 5422 at the workstation). The backend owns the tag format: it detects
the memory layout (Type 5 / Type 2, see `ndef`), decodes every known format
(`nfc.formats`) and writes complete images; the agent only writes blocks whose
content changes, bound to the UID it read before. Spool stations (paired
devices) get the same requests as signed calls to their local API
(`devices.remote`).
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import ConfigDict, Field, model_validator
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
from app.modules.printers import inventory
from app.modules.printers.control import agent_call
from app.modules.printers.inventory.base import Spool
from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import ndef
from app.modules.printers.nfc.bindings import TagAssignment, TagOwner, assign, resolve
from app.modules.printers.nfc.formats import (
    FILAMAN,
    FORMATS,
    TagFormatKey,
    TagReading,
    read_memory,
)
from app.modules.printers.nfc.ndef import ContainerKind, TagError
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

PLUGIN = "nfc"
READ_TIMEOUT = 20
WRITE_TIMEOUT = 45


class NfcReader(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    instance_id: uuid.UUID
    name: str
    # "agent": instance of an agent's nfc plugin; "station": a paired device
    # (spool station) whose id is the instance id.
    kind: Literal["agent", "station"] = "agent"
    agent_id: uuid.UUID | None = None
    # Agent name, or "Spool station".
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
    # Tag family from the reader's ATR, e.g. "ISO 15693" or "NTAG / Ultralight".
    tag_type: str | None = None
    # Memory layout; None when the tag is not NDEF formatted.
    container: ContainerKind | None = None
    memory_bytes: int
    # Bytes a tag image may use when writing.
    capacity: int
    blank: bool
    reading: TagReading | None = None
    # Spool or profile the UID is assigned to.
    owner: TagOwner | None = None
    # Why the memory is no known tag format (when not blank).
    format_error: str | None = None
    written_blocks: list[int] | None = None


class WriteRequest(Schema):
    model_config = ConfigDict(extra="forbid")
    # The profile to write (OpenPrintTag, OpenSpool) ...
    profile_id: uuid.UUID | None = None
    # ... or the FilaMan spool (`tag_format` "filaman").
    spool_id: int | None = Field(default=None, ge=1)
    tag_format: TagFormatKey = TagFormatKey.OPENPRINTTAG
    # UID read before; the write fails when another tag is on the reader.
    expect_uid: str | None = None
    # Required when the tag already holds data.
    overwrite: bool = False

    @model_validator(mode="after")
    def target_fits_format(self) -> WriteRequest:
        if self.tag_format == TagFormatKey.FILAMAN:
            if self.spool_id is None or self.profile_id is not None:
                raise ValueError("FilaMan tags are written for a spool: set spool_id")
        elif self.profile_id is None or self.spool_id is not None:
            raise ValueError("Profile tag formats need profile_id")
        return self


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


# Spool stations ---------------------------------------------------------------

STATION_LABEL = "Spool station"


async def _stations(session: AsyncSession) -> list[Any]:
    from app.modules.devices.models import Device

    rows = await session.exec(
        select(Device).where(
            Device.enabled == True,  # noqa: E712
            Device.token_hash != None,  # noqa: E711
        )
    )
    return list(rows.all())


def _station_problem(device: Any, action: str) -> str | None:
    """Why the station cannot `action` (read/write), from its inventory."""
    from app.modules.devices.schemas import DevicePublic

    if not DevicePublic.model_validate(device).online:
        return "The station is offline"
    inventory = device.inventory or {}
    if not inventory.get("nfc_reader"):
        return "The station has no working NFC reader"
    actions = str(inventory.get("actions") or "").split(",")
    if f"{PLUGIN}.{action}" not in actions:
        return f"Update the station firmware to {action} tags"
    return None


def _station_reader(device: Any) -> NfcReader:
    read_problem = _station_problem(device, "read")
    write_problem = _station_problem(device, "write")
    return NfcReader(
        instance_id=device.id,
        name=device.name,
        kind="station",
        agent_name=STATION_LABEL,
        online=read_problem != "The station is offline",
        can_read=read_problem is None,
        can_write=write_problem is None,
        problem=read_problem,
    )


async def list_readers(session: AsyncSession) -> list[NfcReader]:
    stations = [_station_reader(device) for device in await _stations(session)]
    agents = (await session.exec(select(Agent).where(Agent.enabled == True))).all()  # noqa: E712
    pairs = [(agent, instance) for agent in agents for instance in _instances(agent)]
    if not pairs:
        return stations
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
    return result + stations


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
    from app.modules.devices import remote
    from app.modules.devices.models import Device

    device = await session.get(Device, instance_id)
    if device is not None and device.enabled and device.token_hash is not None:
        problem = _station_problem(device, action)
        if problem:
            raise DomainError(status_code=409, detail=problem)
        # Signed request to the station's local API (it answers right away).
        return await remote.call(device, f"/api/v1/{PLUGIN}/{action}", payload, timeout)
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
    """Type 5 image size: memory minus 8 bytes (as the reference tools do)."""
    return max(0, min((memory_bytes - 8) // 8 * 8, 2040))


# PC/SC part 3 ATR of contactless cards: RID, standard byte, card name.
PCSC_RID = bytes.fromhex("A000000306")
ISO14443A_3 = 0x03
ISO15693 = range(0x09, 0x0D)
CARD_NAMES = {
    0x0001: "MIFARE Classic 1K",
    0x0002: "MIFARE Classic 4K",
    0x0003: "NTAG / Ultralight",
    0x0026: "MIFARE Mini",
}


def tag_type(atr_hex: object) -> tuple[str | None, ContainerKind | None]:
    """Tag family and its NDEF layout from the ATR; (None, None) if unknown."""
    try:
        atr = bytes.fromhex(str(atr_hex or ""))
    except ValueError:
        return None, None
    index = atr.find(PCSC_RID)
    if index < 0 or len(atr) < index + 8:
        return None, None
    standard = atr[index + 5]
    if standard in ISO15693:
        return "ISO 15693", "type5"
    if standard == ISO14443A_3:
        name = CARD_NAMES.get(int.from_bytes(atr[index + 6 : index + 8], "big"))
        if name == "NTAG / Ultralight":
            return name, "type2"
        return name or "ISO 14443A", None
    return None, None


def _reader_name(result: dict[str, Any]) -> str | None:
    reader = result.get("reader")
    return reader if isinstance(reader, str) else None


async def _scan(session: AsyncSession, instance_id: uuid.UUID) -> tuple[NfcTag, int]:
    """The tag and the reader's block size."""
    result = await call(session, instance_id, "read", {}, READ_TIMEOUT)
    try:
        memory = bytes.fromhex(str(result.get("memory", "")))
    except ValueError:
        raise DomainError(
            status_code=502, detail="NFC reader returned invalid data"
        ) from None
    label, family = tag_type(result.get("atr"))
    if result.get("atr") is None:  # stations name the tag and its layout
        label = str(result["tag_type"]) if result.get("tag_type") else None
        family = "type2" if result.get("container") == "type2" else None
    uid = str(result.get("uid") or "")
    owner = await resolve(session, uid) if uid else None
    if not memory:
        if not uid:
            raise DomainError(
                status_code=409, detail="The tag memory could not be read"
            )
        # ID tag: the memory is not readable (e.g. MIFARE Classic needs
        # authentication), the UID still identifies it.
        reason = (
            f"{label} memory needs authentication; the tag works as ID tag"
            if label and label.startswith("MIFARE")
            else "The tag memory could not be read; the tag works as ID tag"
        )
        tag = NfcTag(
            uid=uid,
            reader=_reader_name(result),
            tag_type=label,
            memory_bytes=0,
            capacity=0,
            blank=False,
            owner=owner,
            format_error=reason,
        )
        return tag, ndef.BLOCK
    block_size = result.get("block_size")
    tag = NfcTag(
        uid=uid,
        reader=_reader_name(result),
        tag_type=label,
        memory_bytes=len(memory),
        capacity=0,
        blank=False,
        owner=owner,
    )
    try:
        area: ndef.Container | None = ndef.container(memory, family)
    except TagError as exc:
        area = None
        if family == "type2":
            tag.format_error = str(exc.detail)
        else:  # Type 5 without CC: blank or foreign data
            tag.container = "type5"
            tag.capacity = capacity_for(len(memory))
            tag.blank = not any(memory)
    if area is not None:
        tag.container = area.kind
        tag.capacity = (
            capacity_for(len(memory)) if area.kind == "type5" else area.data_size
        )
        try:
            tag.blank = not ndef.message(memory, area)
        except TagError:
            tag.blank = False
    if not tag.blank and tag.format_error is None:
        try:
            tag.reading = await read_memory(
                session, memory, area.kind if area else None
            )
        except TagError as exc:
            tag.format_error = str(exc.detail)
    if tag.reading is not None and tag.reading.spool_id is not None:
        tag.reading.spool = await _tag_spool(session, tag.reading.spool_id)
    return tag, block_size if isinstance(block_size, int) else ndef.BLOCK


async def _filaman_spool(session: AsyncSession, spool_id: int) -> Spool:
    """A FilaMan spool with its synced profile; 409 if FilaMan is not in use."""
    from app.modules.printers.materials.profiles import link_spools

    if await inventory.mode() != "filaman":
        raise DomainError(
            status_code=409,
            detail="FilaMan spool tags need FilaMan as spool inventory",
        )
    spool = await inventory.provider("filaman", session).get_spool(spool_id)
    linked: list[Spool] = await link_spools(session, "filaman", [spool])
    return linked[0]


async def _tag_spool(session: AsyncSession, spool_id: int) -> Spool | None:
    """The spool a FilaMan tag names, when FilaMan is in use and reachable."""
    try:
        return await _filaman_spool(session, spool_id)
    except DomainError:
        return None  # other inventory, unknown spool or FilaMan unreachable


async def read_tag(session: AsyncSession, instance_id: uuid.UUID) -> NfcTag:
    return (await _scan(session, instance_id))[0]


async def write_profile(
    session: AsyncSession, instance_id: uuid.UUID, body: WriteRequest, actor: str
) -> NfcTag:
    """Write a profile (OpenPrintTag, OpenSpool) or a FilaMan spool tag."""
    spool: Spool | None = None
    build: Callable[[NfcTag], bytes]
    if body.tag_format == TagFormatKey.FILAMAN:
        assert body.spool_id is not None  # checked by WriteRequest
        spool = await _filaman_spool(session, body.spool_id)
        spool_profile = (
            await session.get(FilamentProfile, spool.profile_id)
            if spool.profile_id is not None
            else None
        )
        spool_id = spool.id
        label = FILAMAN.label
        target = f"spool {spool.id} ({spool.title})"

        def build(tag: NfcTag) -> bytes:
            assert tag.container is not None
            return FILAMAN.image(spool_id, spool_profile, tag.container, tag.capacity)

    else:
        profile = await session.get(FilamentProfile, body.profile_id)
        if profile is None:
            raise DomainError(status_code=404, detail="Filament profile not found")
        tag_format = FORMATS[body.tag_format]
        label = tag_format.label
        target = f"profile {profile.name}"

        def build(tag: NfcTag) -> bytes:
            assert tag.container is not None and profile is not None
            return tag_format.image(profile, tag.container, tag.capacity)

    current, block_size = await _scan(session, instance_id)
    if body.expect_uid and current.uid != body.expect_uid.upper():
        raise DomainError(
            status_code=409, detail=f"A different tag is on the reader ({current.uid})"
        )
    if not current.memory_bytes:
        raise DomainError(status_code=422, detail=str(current.format_error))
    if not current.blank and not body.overwrite:
        raise DomainError(
            status_code=409,
            detail="The tag already holds data; confirm to overwrite it",
        )
    if current.container is None:
        raise DomainError(
            status_code=422,
            detail="The tag is not NDEF formatted; format it with an NFC tool first",
        )
    if current.container == "type2" and block_size != ndef.BLOCK:
        raise DomainError(
            status_code=422,
            detail="NTAG tags need block_size 4 in the reader configuration",
        )
    image = ndef.pad_blocks(build(current), block_size)
    start_block = (
        0 if current.container == "type5" else ndef.TYPE2_DATA_OFFSET // block_size
    )
    result = await call(
        session,
        instance_id,
        "write",
        {"data": image.hex(), "start_block": start_block, "expect_uid": current.uid},
        WRITE_TIMEOUT,
    )
    session.add(
        AuditLog(
            username=actor,
            action="nfc.tag_written",
            message=f"{label} {current.uid}: {target}",
        )
    )
    await commit(session)
    if spool is not None:
        # Also by UID, like FilaMan stations do (FilaMan moves it off other spools).
        try:
            await assign(session, current.uid, TagAssignment(spool_id=spool.id), actor)
        except DomainError as exc:
            raise DomainError(
                status_code=502,
                detail=f"The tag was written, but FilaMan did not take its UID: {exc.detail}",
            ) from None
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


@router.get("/readers", response_model=list[NfcReader], dependencies=[Reader])
async def readers(session: SessionDep) -> list[NfcReader]:
    """NFC reader instances on agents and whether they can be used."""
    return await list_readers(session)


@router.post("/{instance_id}/read", response_model=NfcTag, dependencies=[Reader])
async def read(instance_id: uuid.UUID, session: SessionDep) -> NfcTag:
    """Read the tag on the reader and decode its filament format."""
    return await read_tag(session, instance_id)


@router.post("/{instance_id}/write", response_model=NfcTag)
async def write(
    instance_id: uuid.UUID, body: WriteRequest, session: SessionDep, user: Operator
) -> NfcTag:
    """Write a filament profile in a tag format, or a FilaMan spool tag
    (`tag_format` "filaman" with `spool_id`), to the tag on the reader."""
    return await write_profile(session, instance_id, body, user.email)

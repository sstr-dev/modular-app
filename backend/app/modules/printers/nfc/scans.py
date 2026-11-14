"""Scan actions: tags placed on an agent's NFC reader (`nfc.tag` events).

Each scan resolves the tag's owner (spool or profile, see `nfc.bindings`) and
is kept in Redis (last 50, one day) so every API process sees it. Clients
subscribe over JSON-RPC (`nfc.scans.subscribe`): Pub/Sub carries only an
invalidation, the scans are read from the list. A reader with a scan action
assigns the scanned spool (or profile) to its printer's tool right away, e.g. a
reader mounted at the printer. Without Redis, scans still run their action but
are not shown.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import ConfigDict, Field, ValidationError
from redis.exceptions import RedisError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.rpc import Connection, Params, register
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.domain_events import AgentDataReceived
from app.core.event_bus import EventBus, EventScope
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Schema
from app.modules.agents import events as agent_events
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration
from app.modules.agents.store import AgentStore, communication_store
from app.modules.printers.materials import service as filament_service
from app.modules.printers.models import FilamentProfile, NfcReaderSetting, Printer
from app.modules.printers.nfc.bindings import TagOwner, resolve
from app.modules.rbac.dependencies import require_permission

logger = logging.getLogger(__name__)
SCAN_TOPIC = "nfc.tag"
MAX_SCANS = 50
SCAN_TTL_SECONDS = 24 * 3600


class TagScan(Schema):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    id: uuid.UUID
    at: datetime
    instance_id: uuid.UUID
    reader_name: str | None = None
    uid: str
    owner: TagOwner | None = None
    # What the reader's scan action did, or why it failed.
    action: str | None = None
    error: str | None = None


class ReaderAction(Schema):
    model_config = ConfigDict(extra="forbid")
    # None: no automatic action (scans are only shown).
    printer_id: uuid.UUID | None = None
    tool: int = Field(default=0, ge=0, lt=16)


class ReaderActionPublic(ReaderAction):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    instance_id: uuid.UUID


def _key(store: AgentStore) -> str:
    return f"{store.settings.AGENT_COMMS_PREFIX}:nfc:scans"


def _channel(store: AgentStore) -> str:
    return f"{_key(store)}:updates"


async def remember(scan: TagScan) -> None:
    """Store the scan and notify subscribers (invalidation only)."""
    with suppress(RedisError, OSError):
        async with communication_store() as store:
            async with store.redis.pipeline(transaction=True) as pipeline:
                pipeline.lpush(_key(store), scan.model_dump_json())
                pipeline.ltrim(_key(store), 0, MAX_SCANS - 1)
                pipeline.expire(_key(store), SCAN_TTL_SECONDS)
                pipeline.publish(_channel(store), "changed")
                await pipeline.execute()


async def _read(store: AgentStore, after: datetime | None) -> list[TagScan]:
    result = []
    rows: list[str] = await store.redis.lrange(  # type: ignore[misc]
        _key(store), 0, MAX_SCANS - 1
    )
    for raw in rows:
        try:
            scan = TagScan.model_validate_json(raw)
        except ValidationError:
            continue
        if after is None or scan.at > after:
            result.append(scan)
    return result


async def recent(after: datetime | None = None) -> list[TagScan]:
    """Scans newer than `after`, newest first; empty without Redis."""
    try:
        async with communication_store() as store:
            return await _read(store, after)
    except RedisError, OSError:
        return []


async def _reader_name(session: AsyncSession, instance_id: uuid.UUID) -> str | None:
    for agent in (await session.exec(select(Agent))).all():
        try:
            config = AgentConfiguration.model_validate(agent.configuration)
        except ValueError:
            continue
        for item in config.module_instances():
            if item.id == instance_id:
                return item.name or "NFC reader"
    return None


async def _run_action(
    session: AsyncSession, setting: NfcReaderSetting, owner: TagOwner, actor: str
) -> str | None:
    """Assign the owner to the reader's printer tool; description or None."""
    from app.modules.printers.inventory.router import assign_spool

    if setting.printer_id is None or not owner.source:
        return None
    printer = await session.get(Printer, setting.printer_id)
    if printer is None:
        raise DomainError(status_code=404, detail="The reader's printer is gone")
    tool = f" T{setting.tool}" if printer.tool_count > 1 else ""
    if owner.spool is not None:
        await assign_spool(session, printer.id, owner.spool.id, actor, setting.tool)
        return f"Spool #{owner.spool.id} assigned to {printer.name}{tool}"
    profile = await session.get(FilamentProfile, owner.profile_id)
    if profile is None:
        return None
    await filament_service.set_loaded_filament(
        session, printer.id, profile.material, None, actor, setting.tool, profile.id
    )
    return f"Profile {profile.name} loaded in {printer.name}{tool}"


async def handle_scan(
    session: AsyncSession, instance_id: uuid.UUID, uid: str
) -> TagScan:
    """Resolve, run the reader's action and remember the scan."""
    from app.modules.printers.service import notify_dashboard

    name = await _reader_name(session, instance_id)
    scan = TagScan(
        id=uuid.uuid4(),
        at=get_datetime_utc(),
        instance_id=instance_id,
        reader_name=name,
        uid=uid,
    )
    try:
        scan.owner = await resolve(session, uid)
        setting = await session.get(NfcReaderSetting, instance_id)
        if setting is not None:
            scan.action = await _run_action(
                session, setting, scan.owner, f"NFC {name or 'reader'}"
            )
            if scan.action:
                await notify_dashboard()
    except DomainError as exc:
        scan.error = str(exc.detail)
    await remember(scan)
    return scan


class ScanWatcher:
    """Handles `nfc.tag` events of agents; one instance per API process."""

    def __init__(self, bus: EventBus, sessions: Callable[[], AsyncSession]):
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        agent_events.subscribe(
            self.scope, "agents.data_received", self.receive, message_type="event"
        )

    async def receive(
        self, _event: str, data: AgentDataReceived, _caller: object = None
    ) -> None:
        if data.topic != SCAN_TOPIC or data.instance_id is None:
            return
        uid = data.payload.get("uid")
        if data.payload.get("present") is not True or not isinstance(uid, str):
            return
        try:
            async with self.sessions() as session:
                await handle_scan(session, data.instance_id, uid)
        except Exception as exc:
            # Never break agent ingestion because a scan could not be handled.
            logger.warning("NFC scan handling failed (%s)", type(exc).__name__)

    def close(self) -> None:
        self.scope.close()


async def set_reader_action(
    session: AsyncSession, instance_id: uuid.UUID, body: ReaderAction
) -> ReaderActionPublic:
    if await _reader_name(session, instance_id) is None:
        raise DomainError(status_code=404, detail="NFC reader not found")
    if body.printer_id is not None:
        printer = await session.get(Printer, body.printer_id)
        if printer is None:
            raise DomainError(status_code=404, detail="Printer not found")
        if body.tool >= printer.tool_count:
            raise DomainError(status_code=422, detail="Unknown tool")
    setting = await session.get(NfcReaderSetting, instance_id) or NfcReaderSetting(
        instance_id=instance_id
    )
    setting.printer_id, setting.tool = body.printer_id, body.tool
    setting.updated_at = get_datetime_utc()
    session.add(setting)
    await commit(session)
    return ReaderActionPublic(
        instance_id=instance_id, printer_id=setting.printer_id, tool=setting.tool
    )


router = APIRouter(
    prefix="/nfc",
    tags=["nfc"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
Reader = Depends(require_permission("printers:read"))
Operator = Depends(require_permission("printers:operate"))


@router.get("/scans", response_model=list[TagScan], dependencies=[Reader])
async def read_scans(
    after: Annotated[datetime | None, Query()] = None,
) -> list[TagScan]:
    """Recent tag scans on agents' NFC readers, newest first."""
    return await recent(after)


@router.get(
    "/reader-actions", response_model=list[ReaderActionPublic], dependencies=[Reader]
)
async def read_reader_actions(session: SessionDep) -> list[ReaderActionPublic]:
    """Scan actions of NFC readers."""
    rows = (await session.exec(select(NfcReaderSetting))).all()
    return [
        ReaderActionPublic(
            instance_id=row.instance_id, printer_id=row.printer_id, tool=row.tool
        )
        for row in rows
    ]


@router.put(
    "/reader-actions/{instance_id}",
    response_model=ReaderActionPublic,
    dependencies=[Operator],
)
async def update_reader_action(
    instance_id: uuid.UUID, body: ReaderAction, session: SessionDep
) -> ReaderActionPublic:
    """Assign scanned spools/profiles to a printer tool, or only show scans."""
    return await set_reader_action(session, instance_id, body)


# Live: JSON-RPC subscription -------------------------------------------------


class ScanSubscription(Params):
    pass


async def subscribe_scans(
    connection: Connection, params: ScanSubscription
) -> dict[str, str]:
    """Frames: `{"type": "ready", "latest": <time of the newest stored scan>}`
    once, then `{"type": "scans", "scans": [...]}` with the scans since the
    previous frame, newest first (older scans are not sent)."""
    del params

    async def updates(identity: str) -> None:
        async with communication_store() as store, store.redis.pubsub() as channel:
            await channel.subscribe(_channel(store))
            stored = await _read(store, None)
            last = stored[0].at if stored else None
            await connection.notify(
                "nfc.scans",
                {
                    "subscription": identity,
                    "type": "ready",
                    "latest": last.isoformat() if last else None,
                },
            )
            while True:
                await channel.get_message(ignore_subscribe_messages=True, timeout=15)
                async with connection.factory() as session:
                    await connection.authorize(session, "printers:read")
                scans = await _read(store, last)
                if not scans:
                    continue
                last = scans[0].at
                await connection.notify(
                    "nfc.scans",
                    {
                        "subscription": identity,
                        "type": "scans",
                        "scans": [scan.model_dump(mode="json") for scan in scans],
                    },
                )

    return {"subscription": connection.subscribe(updates)}


register(
    "nfc.scans.subscribe",
    ScanSubscription,
    subscribe_scans,
    permission="printers:read",
)

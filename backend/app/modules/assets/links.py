"""Links from assets and services to this app's printers, stations and agents.

The printer, device and agent modules keep their records (credentials, live
state, configuration); assets only point to them through `asset_external_ref`
(`system="internal"`). Printers and stations link to assets, agents to
services. Source data is read when links are listed and kept in `data`, so a
deleted source object still shows its last state; nothing is written back.

Details are shown only to users who may read the source module: printers need
`printers:read`, stations and agents are superuser-only.
"""

import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, Literal

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.agents.models import Agent
from app.modules.assets import cmdb, host_inventory, inventory_links
from app.modules.assets.lifecycle import AssetStatus
from app.modules.assets.models import (
    Asset,
    AssetEvent,
    AssetExternalRef,
    CiRelation,
    Service,
)
from app.modules.assets.schemas import (
    AssetCreate,
    LinkCreate,
    LinkedObjectType,
    LinkRecord,
    ServiceFields,
)
from app.modules.audit.service import write_audit_log
from app.modules.devices.models import Device
from app.modules.printers.models import Printer, PrintJob
from app.modules.users.models import User

SYSTEM = "internal"
LABELS: dict[str, str] = {"printer": "printer", "device": "station", "agent": "agent"}
TARGET: dict[str, Literal["asset", "service"]] = {
    "printer": "asset",
    "device": "asset",
    "agent": "service",
}
MAX_CANDIDATES = 500


def can_read(object_type: str, user: User, keys: frozenset[str]) -> bool:
    if user.is_superuser:
        return True
    return object_type == "printer" and "printers:read" in keys


def _visible(ref: AssetExternalRef, user: User, keys: frozenset[str]) -> bool:
    """External inventories: everyone who sees the asset; this app's
    objects: only with read access to their module."""
    return ref.system != SYSTEM or can_read(ref.object_type, user, keys)


def _label(ref: AssetExternalRef) -> str:
    if ref.system == SYSTEM:
        return LABELS.get(ref.object_type, ref.object_type)
    return inventory_links.label(ref.system, ref.object_type)


def _iso(value: datetime | None) -> str | None:
    """ISO time; naive values (SQLite) are UTC like everything stored."""
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


# Reading the source modules


async def _printers(
    session: AsyncSession, ids: Iterable[uuid.UUID] | None
) -> dict[str, dict[str, Any]]:
    stats = (
        select(
            PrintJob.printer_id,
            func.count().label("jobs"),
            func.coalesce(func.sum(PrintJob.print_duration), 0).label("seconds"),
        )
        .group_by(col(PrintJob.printer_id))
        .subquery()
    )
    statement = select(Printer, stats.c.jobs, stats.c.seconds).outerjoin(
        stats, stats.c.printer_id == Printer.id
    )
    if ids is not None:
        statement = statement.where(col(Printer.id).in_(list(ids)))
    rows = (await session.exec(statement.limit(MAX_CANDIDATES))).all()
    return {
        str(printer.id): {
            "name": printer.name,
            "detail": printer.provider,
            "model": printer.detected_model or printer.model,
            "version": printer.detected_version,
            "active": printer.is_active and printer.decommissioned_at is None,
            "print_hours": round(float(seconds or 0) / 3600, 1),
            "print_jobs": int(jobs or 0),
            "url": f"/printer-dashboard/{printer.id}",
        }
        for printer, jobs, seconds in rows
    }


async def _devices(
    session: AsyncSession, ids: Iterable[uuid.UUID] | None
) -> dict[str, dict[str, Any]]:
    statement = select(Device)
    if ids is not None:
        statement = statement.where(col(Device.id).in_(list(ids)))
    rows = (await session.exec(statement.limit(MAX_CANDIDATES))).all()
    return {
        str(device.id): {
            "name": device.name,
            "detail": device.kind,
            "version": device.firmware,
            "active": device.enabled,
            "last_seen_at": _iso(device.last_seen_at),
            "address": device.last_ip,
            "url": "/devices",
        }
        for device in rows
    }


async def _agents(
    session: AsyncSession, ids: Iterable[uuid.UUID] | None
) -> dict[str, dict[str, Any]]:
    statement = select(Agent)
    if ids is not None:
        statement = statement.where(col(Agent.id).in_(list(ids)))
    rows = (await session.exec(statement.limit(MAX_CANDIDATES))).all()
    return {
        str(agent.id): {
            "name": agent.name,
            "detail": agent.agent_type,
            "version": agent.agent_version,
            "active": agent.enabled,
            "last_seen_at": _iso(agent.last_seen_at),
            "url": "/agents",
        }
        for agent in rows
    }


READERS = {"printer": _printers, "device": _devices, "agent": _agents}


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


async def read_sources(
    session: AsyncSession, object_type: str, external_ids: Iterable[str] | None
) -> dict[str, dict[str, Any]]:
    ids = None
    if external_ids is not None:
        ids = [item for item in map(_uuid, external_ids) if item]
    return await READERS[object_type](session, ids)


async def _agent_printers(session: AsyncSession) -> dict[str, set[str]]:
    """Printer ids per agent id, from the agent configurations."""
    result: dict[str, set[str]] = {}
    for agent_id, configuration in (
        await session.exec(select(Agent.id, Agent.configuration))
    ).all():
        instances = (configuration or {}).get("instances") or (configuration or {}).get(
            "modules", []
        )
        result[str(agent_id)] = {
            str(item["config"]["printer_id"])
            for item in instances
            if isinstance(item, dict)
            and isinstance(item.get("config"), dict)
            and item["config"].get("printer_id")
        }
    return result


# Listing


def _public(ref: AssetExternalRef, target_name: str, visible: bool) -> dict[str, Any]:
    data = ref.data or {}
    return {
        **ref.model_dump(),
        "target_name": target_name,
        "name": data.get("name") or _label(ref),
        "label": _label(ref),
        "host_inventory": ref.system != SYSTEM and host_inventory.supports(ref.system),
        "missing": ref.missing_since is not None,
        "details": data if visible and data else None,
    }


async def _refresh(session: AsyncSession, refs: list[AssetExternalRef]) -> None:
    """Read current source data; mark (once) links whose source is gone."""
    now = get_datetime_utc()
    by_type: dict[str, list[AssetExternalRef]] = {}
    for ref in refs:
        if ref.system == SYSTEM and ref.object_type in READERS:
            by_type.setdefault(ref.object_type, []).append(ref)
    changed = False
    for object_type, items in by_type.items():
        found = await read_sources(
            session, object_type, [ref.external_id for ref in items]
        )
        for ref in items:
            data = found.get(ref.external_id)
            if data is not None:
                url = data.pop("url", None)
                if ref.data != data or ref.url != url or ref.missing_since:
                    ref.data, ref.url, ref.missing_since = data, url, None
                    changed = True
                ref.last_synced_at = now
            elif ref.missing_since is None:
                ref.missing_since = now
                changed = True
                if ref.asset_id:
                    name = (ref.data or {}).get("name", ref.external_id)
                    session.add(
                        AssetEvent(
                            asset_id=ref.asset_id,
                            kind="note",
                            note=f"Linked {LABELS[object_type]} {name} was deleted",
                            source="internal",
                        )
                    )
    external = [ref for ref in refs if ref.system != SYSTEM]
    if external and await inventory_links.refresh(session, external):
        changed = True
    if changed or by_type:
        await commit(session)


async def _target_names(
    session: AsyncSession, refs: list[AssetExternalRef]
) -> dict[uuid.UUID, str]:
    asset_ids = [ref.asset_id for ref in refs if ref.asset_id]
    service_ids = [ref.service_id for ref in refs if ref.service_id]
    names: dict[uuid.UUID, str] = {}
    if asset_ids:
        names.update(
            (await session.exec(
                select(Asset.id, Asset.name).where(col(Asset.id).in_(asset_ids))
            )).all()
        )  # fmt: skip
    if service_ids:
        names.update(
            (await session.exec(
                select(Service.id, Service.name)
                .where(col(Service.id).in_(service_ids))
            )).all()
        )  # fmt: skip
    return names


async def publish(
    session: AsyncSession,
    refs: list[AssetExternalRef],
    user: User,
    keys: frozenset[str],
) -> list[dict[str, Any]]:
    await _refresh(session, refs)
    names = await _target_names(session, refs)
    return [
        _public(
            ref,
            names.get(ref.asset_id or ref.service_id or uuid.uuid4(), ""),
            _visible(ref, user, keys),
        )
        for ref in refs
    ]


async def list_links(
    session: AsyncSession,
    user: User,
    keys: frozenset[str],
    *,
    asset_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    if (asset_id is None) == (service_id is None):
        raise DomainError(status_code=422, detail="Give asset_id or service_id")
    column = AssetExternalRef.asset_id if asset_id else AssetExternalRef.service_id
    refs = list(
        (
            await session.exec(
                select(AssetExternalRef)
                .where(col(column) == (asset_id or service_id))
                .order_by(col(AssetExternalRef.created_at))
            )
        ).all()
    )
    data = await publish(session, refs, user, keys)
    return {"data": data, "count": len(data)}


async def lookup(
    session: AsyncSession,
    user: User,
    keys: frozenset[str],
    object_type: LinkedObjectType,
    external_id: str,
) -> dict[str, Any] | None:
    """The link of one printer, station or agent, if any."""
    ref = (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == SYSTEM,
                col(AssetExternalRef.object_type) == object_type,
                col(AssetExternalRef.external_id) == external_id,
            )
        )
    ).first()
    return (await publish(session, [ref], user, keys))[0] if ref else None


async def targets(
    session: AsyncSession, object_type: LinkedObjectType
) -> list[dict[str, Any]]:
    """Asset or service of every linked printer, station or agent of a type
    (for lists: one query instead of one lookup per row)."""
    refs = list(
        (
            await session.exec(
                select(AssetExternalRef).where(
                    col(AssetExternalRef.system) == SYSTEM,
                    col(AssetExternalRef.object_type) == object_type,
                )
            )
        ).all()
    )
    names = await _target_names(session, refs)
    result = []
    for ref in refs:
        target = ref.asset_id or ref.service_id
        result.append({
            "external_id": ref.external_id,
            "asset_id": ref.asset_id,
            "service_id": ref.service_id,
            "target_name": names.get(target, "") if target else "",
        })  # fmt: skip
    return result


async def candidates(
    session: AsyncSession, user: User, keys: frozenset[str]
) -> dict[str, Any]:
    """Printers, stations and agents (that the user may see) without a link."""
    linked = set(
        (
            await session.exec(
                select(AssetExternalRef.object_type, AssetExternalRef.external_id)
                .where(col(AssetExternalRef.system) == SYSTEM)
            )
        ).all()
    )  # fmt: skip
    result: list[dict[str, Any]] = []
    for object_type in READERS:
        if not can_read(object_type, user, keys):
            continue
        for external_id, data in (
            await read_sources(session, object_type, None)
        ).items():
            if (object_type, external_id) not in linked:
                result.append({
                    "object_type": object_type, "external_id": external_id,
                    "name": data["name"], "detail": data.get("detail"),
                    "model": data.get("model"),
                })  # fmt: skip
    result.sort(key=lambda item: (item["object_type"], item["name"].lower()))
    return {"data": result, "count": len(result)}


# Linking


async def _relate(
    session: AsyncSession, printer_asset: uuid.UUID, agent_service: uuid.UUID
) -> None:
    """Printer asset depends on the agent service (optional: prints without)."""
    try:
        await cmdb.check_duplicate(session, "depends_on", printer_asset, agent_service)
        await cmdb.check_cycle(session, "depends_on", printer_asset, agent_service)
    except DomainError:
        return
    session.add(
        CiRelation(
            kind="depends_on",
            source_asset_id=printer_asset,
            target_service_id=agent_service,
            required=False,
            note="Printer agent",
            source=SYSTEM,
        )
    )


async def _auto_relations(session: AsyncSession, ref: AssetExternalRef) -> None:
    """Relate linked printers to the service of the agent that runs them."""
    if ref.object_type not in ("printer", "agent"):
        return
    refs = (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == SYSTEM,
                col(AssetExternalRef.object_type).in_(("printer", "agent")),
            )
        )
    ).all()
    printer_assets = {
        item.external_id: item.asset_id
        for item in refs
        if item.object_type == "printer" and item.asset_id
    }
    agent_services = {
        item.external_id: item.service_id
        for item in refs
        if item.object_type == "agent" and item.service_id
    }
    for agent_id, printer_ids in (await _agent_printers(session)).items():
        service_id = agent_services.get(agent_id)
        if service_id is None:
            continue
        if ref.object_type == "agent" and agent_id != ref.external_id:
            continue
        for printer_id in printer_ids:
            if ref.object_type == "printer" and printer_id != ref.external_id:
                continue
            asset_id = printer_assets.get(printer_id)
            if asset_id:
                await _relate(session, asset_id, service_id)


async def _source(
    session: AsyncSession, object_type: str, external_id: str
) -> dict[str, Any]:
    data = (await read_sources(session, object_type, [external_id])).get(external_id)
    if data is None:
        raise DomainError(
            status_code=404, detail=f"The {LABELS[object_type]} does not exist"
        )
    return data


async def link(
    session: AsyncSession,
    body: LinkCreate,
    user: User,
    keys: frozenset[str],
) -> dict[str, Any]:
    if not can_read(body.object_type, user, keys):
        raise DomainError(
            status_code=403,
            detail=f"Reading this {LABELS[body.object_type]} is not allowed",
        )
    target = TARGET[body.object_type]
    if (target == "asset") != (body.asset_id is not None):
        raise DomainError(
            status_code=422,
            detail=f"A {LABELS[body.object_type]} links to {'an asset' if target == 'asset' else 'a service'}",
        )
    data = await _source(session, body.object_type, body.external_id)
    if body.asset_id and await session.get(Asset, body.asset_id) is None:
        raise DomainError(status_code=422, detail="Asset does not exist")
    if body.service_id and await session.get(Service, body.service_id) is None:
        raise DomainError(status_code=422, detail="Service does not exist")
    existing = (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == SYSTEM,
                col(AssetExternalRef.object_type) == body.object_type,
                col(AssetExternalRef.external_id) == body.external_id,
            )
        )
    ).first()
    if existing is not None:
        raise DomainError(
            status_code=409,
            detail=f"This {LABELS[body.object_type]} is already linked",
        )
    url = data.pop("url", None)
    ref = AssetExternalRef(
        asset_id=body.asset_id,
        service_id=body.service_id,
        system=SYSTEM,
        object_type=body.object_type,
        external_id=body.external_id,
        url=url,
        data=data,
        last_synced_at=get_datetime_utc(),
    )
    session.add(ref)
    if body.asset_id:
        session.add(
            AssetEvent(
                asset_id=body.asset_id,
                kind="note",
                note=f"Linked to {LABELS[body.object_type]} {data['name']}",
                source="user",
                actor_id=user.id,
            )
        )
    await session.flush()
    await _auto_relations(session, ref)
    await write_audit_log(
        session,
        user.email,
        "assets.link.create",
        message=f"{body.object_type} {data['name']}",
    )
    await commit(session)
    return (await publish(session, [ref], user, keys))[0]


def _slug(name: str) -> str:
    key = re.sub(r"[^a-z0-9_.-]+", "-", name.lower()).strip("-._")
    return key[:60] or "agent"


async def free_key(session: AsyncSession, name: str) -> str:
    base = _slug(name)
    key = base
    for number in range(2, 1000):
        clash = await session.exec(
            select(Service.id).where(
                col(Service.key) == key, col(Service.environment) == "prod"
            )
        )
        if clash.first() is None:
            return key
        key = f"{base[:60]}-{number}"
    raise DomainError(status_code=409, detail="No free service key")


async def record(
    session: AsyncSession,
    body: LinkRecord,
    user: User,
    keys: frozenset[str],
) -> dict[str, Any]:
    """Create the asset or service for a source object and link it."""
    from app.modules.assets import service as assets_service  # noqa: PLC0415

    if not can_read(body.object_type, user, keys):
        raise DomainError(
            status_code=403,
            detail=f"Reading this {LABELS[body.object_type]} is not allowed",
        )
    data = await _source(session, body.object_type, body.external_id)
    if TARGET[body.object_type] == "service":
        service = await cmdb.save_service(
            session,
            None,
            ServiceFields(
                key=await free_key(session, data["name"]),
                name=data["name"],
                kind="technical",
                version=data.get("version"),
                description="Printer agent of this app.",
            ),
            user,
        )
        target = {"service_id": service["id"]}
    else:
        if body.type_id is None:
            raise DomainError(status_code=422, detail="Choose an asset type")
        asset = await assets_service.create_asset(
            session,
            AssetCreate(
                name=data["name"][:128],
                type_id=body.type_id,
                location_id=body.location_id,
                status=AssetStatus.IN_USE
                if data.get("active")
                else AssetStatus.IN_STOCK,
                notes=f"Model: {data['model']}" if data.get("model") else None,
            ),
            user,
        )
        target = {"asset_id": asset["id"]}
    return await link(
        session,
        LinkCreate(
            object_type=body.object_type, external_id=body.external_id, **target
        ),
        user,
        keys,
    )


async def unlink(session: AsyncSession, link_id: uuid.UUID, user: User) -> None:
    ref = await session.get(AssetExternalRef, link_id)
    if ref is None:
        raise DomainError(status_code=404, detail="Link not found")
    name = (ref.data or {}).get("name", ref.external_id)
    if ref.asset_id:
        session.add(
            AssetEvent(
                asset_id=ref.asset_id,
                kind="note",
                note=f"Unlinked from {_label(ref)} {name}",
                source="user",
                actor_id=user.id,
            )
        )
    await session.delete(ref)
    await write_audit_log(
        session, user.email, "assets.link.delete", message=f"{ref.object_type} {name}"
    )
    await commit(session)

"""Links from assets and services to objects in external inventories.

Any integration with the `InventorySource` capability (NetBox, Wazuh, later
Hetzner, Proxmox) can be linked; `asset_external_ref.system` is the
integration key. Read-only: the external system stays the source, its last
state is kept in `data` and refreshed when links are listed.
"""

import uuid
from typing import Any

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, get_integration, with_capability
from app.integrations.contracts import (
    InventoryCatalog,
    InventoryRecord,
    InventorySource,
)
from app.modules.assets import cmdb
from app.modules.assets.fields import MAX_TEXT, FieldDefinition, _empty
from app.modules.assets.lifecycle import AssetStatus
from app.modules.assets.models import (
    Asset,
    AssetEvent,
    AssetExternalRef,
    AssetModel,
    AssetType,
    CiRelation,
    Company,
    Location,
    Service,
)
from app.modules.assets.schemas import (
    AssetCreate,
    InventoryLinkCreate,
    InventoryLinkRecord,
    InventoryMasterImport,
    ServiceFields,
)
from app.modules.assets.structured import Report, _child, _finish, split_path
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User

LOCATION_KIND = {"site": "site", "rack": "rack", "location": "other"}


def label(system: str, object_type: str) -> str:
    """e.g. "NetBox device"."""
    try:
        integration = get_integration(system)
    except DomainError:
        return object_type.replace("_", " ")
    return f"{integration.label} {object_type.replace('_', ' ')}"


async def _source(session: AsyncSession, system: str) -> InventorySource:
    integration = get_integration(system)
    if InventorySource not in integration.capabilities:
        raise DomainError(
            status_code=422, detail=f"{integration.label} has no inventory"
        )
    client = await integration.client(session)
    if client is None:
        raise DomainError(
            status_code=409, detail=f"{integration.label} is not configured"
        )
    source: InventorySource = client
    return source


def _check_type(source: InventorySource, system: str, object_type: str) -> None:
    if object_type not in source.object_types:
        raise DomainError(
            status_code=422, detail=f"Unknown object type {object_type} for {system}"
        )


def _data(record: InventoryRecord) -> dict[str, Any]:
    return record.model_dump(mode="json", exclude={"object_type", "external_id", "url"})


async def sources(session: AsyncSession) -> list[dict[str, Any]]:
    """Configured integrations with the inventory capability."""
    result = []
    for integration in with_capability(InventorySource):
        client = await integration.client(session)
        if client is None:
            continue
        source: InventorySource = client
        result.append({
            "system": integration.key,
            "label": integration.label,
            "object_types": [
                {"key": key, "label": text} for key, text in source.object_types.items()
            ],
            "master_data": InventoryCatalog in integration.capabilities,
        })  # fmt: skip
    return result


async def search(
    session: AsyncSession, system: str, object_type: str, q: str | None, limit: int
) -> dict[str, Any]:
    source = await _source(session, system)
    _check_type(source, system, object_type)
    records = await source.search(object_type, q, limit)
    refs = (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == system,
                col(AssetExternalRef.object_type) == object_type,
                col(AssetExternalRef.external_id).in_(
                    [item.external_id for item in records]
                ),
            )
        )
    ).all()
    by_id = {ref.external_id: ref for ref in refs}
    names = await _target_names(session, list(refs))
    serials = await _serial_owners(
        session,
        [
            item.serial
            for item in records
            if item.serial and item.external_id not in by_id
        ],
    )
    data = []
    for record in records:
        ref = by_id.get(record.external_id)
        data.append({
            **record.model_dump(), "system": system,
            "link_id": ref.id if ref else None,
            "linked_to": names.get(ref.asset_id or ref.service_id) if ref else None,
            "same_serial": serials.get((record.serial or "").lower())
            if ref is None else None,
        })  # fmt: skip
    return {"data": data}


async def _serial_owners(session: AsyncSession, serials: list[str]) -> dict[str, str]:
    """Asset names by serial number (lower case), e.g. for a second agent of
    a dual-boot machine."""
    if not serials:
        return {}
    rows = (
        await session.exec(
            select(Asset.serial_number, Asset.name).where(
                func.lower(Asset.serial_number).in_({item.lower() for item in serials})
            )
        )
    ).all()
    return {str(serial).lower(): name for serial, name in rows}


async def _target_names(
    session: AsyncSession, refs: list[AssetExternalRef]
) -> dict[uuid.UUID | None, str]:
    names: dict[uuid.UUID | None, str] = {}
    asset_ids = [ref.asset_id for ref in refs if ref.asset_id]
    service_ids = [ref.service_id for ref in refs if ref.service_id]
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


async def refresh(session: AsyncSession, refs: list[AssetExternalRef]) -> bool:
    """Read the current state of external links; True when something changed.

    An unreachable system keeps the last state; a deleted object marks the
    link missing (once) and notes it on the asset.
    """
    now = get_datetime_utc()
    changed = False
    clients: dict[str, InventorySource | None] = {}
    for ref in refs:
        if ref.system not in clients:
            try:
                clients[ref.system] = await _source(session, ref.system)
            except DomainError:
                clients[ref.system] = None
        source = clients[ref.system]
        if source is None:
            continue
        try:
            record = await source.get(ref.object_type, ref.external_id)
        except IntegrationError:
            continue
        except DomainError as exc:
            if exc.status_code != 404:
                continue
            if ref.missing_since is None:
                ref.missing_since = now
                changed = True
                if ref.asset_id:
                    name = (ref.data or {}).get("name", ref.external_id)
                    session.add(
                        AssetEvent(
                            asset_id=ref.asset_id,
                            kind="note",
                            note=f"Linked {label(ref.system, ref.object_type)} "
                            f"{name} was deleted",
                            source="internal",
                        )
                    )
            continue
        data = _data(record)
        if ref.data != data or ref.url != record.url or ref.missing_since:
            ref.data, ref.url, ref.missing_since = data, record.url, None
        ref.last_synced_at = now
        changed = True
    return changed


async def link(
    session: AsyncSession, body: InventoryLinkCreate, user: User
) -> AssetExternalRef:
    source = await _source(session, body.system)
    _check_type(source, body.system, body.object_type)
    if body.asset_id and await session.get(Asset, body.asset_id) is None:
        raise DomainError(status_code=422, detail="Asset does not exist")
    if body.service_id and await session.get(Service, body.service_id) is None:
        raise DomainError(status_code=422, detail="Service does not exist")
    text = label(body.system, body.object_type)
    existing = (
        await session.exec(
            select(AssetExternalRef.id).where(
                col(AssetExternalRef.system) == body.system,
                col(AssetExternalRef.object_type) == body.object_type,
                col(AssetExternalRef.external_id) == body.external_id,
            )
        )
    ).first()
    if existing is not None:
        raise DomainError(status_code=409, detail=f"This {text} is already linked")
    record = await source.get(body.object_type, body.external_id)
    ref = AssetExternalRef(
        asset_id=body.asset_id,
        service_id=body.service_id,
        system=body.system,
        object_type=body.object_type,
        external_id=body.external_id,
        url=record.url,
        data=_data(record),
        last_synced_at=get_datetime_utc(),
    )
    session.add(ref)
    asset = await session.get(Asset, body.asset_id) if body.asset_id else None
    if asset is not None:
        filled = await fill_missing(session, asset, record)
        session.add(
            AssetEvent(
                asset_id=asset.id,
                kind="note",
                note=f"Linked to {text} {record.name}"
                + (f"; filled in {', '.join(filled)}" if filled else ""),
                source="user",
                actor_id=user.id,
            )
        )
    await write_audit_log(
        session,
        user.email,
        "assets.link.create",
        message=f"{body.system} {body.object_type} {record.name}",
    )
    await commit(session)
    await session.refresh(ref)
    return ref


def spec_value(definition: FieldDefinition, value: Any) -> Any:
    """A spec value in the form a custom field takes, or None: text as is,
    numbers as numbers, a select option the value names (e.g. "Debian GNU/
    Linux 13" → "Debian"; "Other" never)."""
    if value is None or value == "":
        return None
    match definition.type:
        case "text":
            return str(value)[:MAX_TEXT]
        case "number":
            return value if isinstance(value, int | float) else None
        case "select":
            text = str(value).lower()
            return next(
                (
                    option
                    for option in definition.options
                    if option.lower() != "other" and option.lower() in text
                ),
                None,
            )
    return None


async def fill_missing(
    session: AsyncSession, asset: Asset, item: InventoryRecord
) -> list[str]:
    """Take over what the asset lacks from the linked object (serial number,
    host name, asset tag, model or manufacturer, location, and custom fields
    of the asset type named like a spec: CPU, RAM, OS, …); returns what was
    filled in. Values set here are never overwritten."""
    filled: list[str] = []
    if not asset.serial_number and item.serial:
        asset.serial_number = item.serial[:128]
        filled.append("serial number")
    hostname = item.hostname or (
        item.name if item.object_type == "virtual_machine" else None
    )
    if not asset.hostname and hostname:
        asset.hostname = hostname[:255]
        filled.append("host name")
    if not asset.asset_tag and item.asset_tag:
        taken = (
            await session.exec(
                select(Asset.id).where(col(Asset.asset_tag) == item.asset_tag[:64])
            )
        ).first()
        if taken is None:
            asset.asset_tag = item.asset_tag[:64]
            filled.append("asset tag")
    if not asset.model_id and not asset.manufacturer_id and item.manufacturer:
        manufacturer = await _company(session, item.manufacturer)
        if item.model:
            asset.model_id = await _model(
                session, asset.type_id, item.model, manufacturer
            )
            filled.append("model")
        else:
            asset.manufacturer_id = manufacturer
            filled.append("manufacturer")
    if not asset.location_id and item.location_path:
        location = await find_location(session, item.location_path)
        if location is not None:
            asset.location_id = location
            filled.append("location")
    if item.specs:
        kind = await session.get(AssetType, asset.type_id)
        extra = dict(asset.extra_fields or {})
        for raw in kind.field_definitions if kind else []:
            definition = FieldDefinition.model_validate(raw)
            if not _empty(extra.get(definition.key)):
                continue
            value = spec_value(definition, item.specs.get(definition.key))
            if value is not None:
                extra[definition.key] = value
                filled.append(definition.label)
        if extra != (asset.extra_fields or {}):
            asset.extra_fields = extra
    if filled:
        asset.updated_at = get_datetime_utc()
        session.add(asset)
    return filled


async def fill_from_link(
    session: AsyncSession, link_id: uuid.UUID, user: User
) -> list[str]:
    """Fill in the linked asset's empty fields from the external object."""
    ref = await session.get(AssetExternalRef, link_id)
    if ref is None or ref.system == "internal":
        raise DomainError(status_code=404, detail="Link not found")
    asset = await session.get(Asset, ref.asset_id) if ref.asset_id else None
    if asset is None:
        raise DomainError(status_code=422, detail="Only links of assets fill in fields")
    source = await _source(session, ref.system)
    record = await source.get(ref.object_type, ref.external_id)
    filled = await fill_missing(session, asset, record)
    if filled:
        session.add(
            AssetEvent(
                asset_id=asset.id,
                kind="note",
                note=f"Filled in {', '.join(filled)} from "
                f"{label(ref.system, ref.object_type)} {record.name}",
                source="user",
                actor_id=user.id,
            )
        )
        await write_audit_log(
            session,
            user.email,
            "assets.link.fill",
            message=f"{asset.name}: {', '.join(filled)}",
        )
        await commit(session)
    return filled


async def sync(
    session: AsyncSession, system: str | None, dry_run: bool, user: User
) -> dict[str, Any]:
    """Fill in the empty fields of all assets linked to an inventory (one
    system or all), refreshing the links' state on the way. Dry run by
    default: the report shows what would be filled in."""
    query = select(AssetExternalRef).where(
        col(AssetExternalRef.asset_id).is_not(None),
        col(AssetExternalRef.missing_since).is_(None),
        col(AssetExternalRef.system).in_(
            [item.key for item in with_capability(InventorySource)]
        ),
    )
    if system:
        query = query.where(col(AssetExternalRef.system) == system)
    refs = (await session.exec(query.order_by(col(AssetExternalRef.system)))).all()
    report = Report()
    sources: dict[str, InventorySource | DomainError] = {}
    for ref in refs:
        if ref.system not in sources:
            try:
                sources[ref.system] = await _source(session, ref.system)
            except DomainError as exc:
                sources[ref.system] = exc
        source = sources[ref.system]
        text = label(ref.system, ref.object_type)
        name = (ref.data or {}).get("name") or ref.external_id
        if isinstance(source, DomainError):
            report.error(f"{text} {name}", str(source.detail))
            continue
        asset = await session.get(Asset, ref.asset_id)
        if asset is None:
            continue
        try:
            record = await source.get(ref.object_type, ref.external_id)
        except DomainError as exc:
            report.error(f"{asset.name} ({text} {name})", str(exc.detail))
            continue
        ref.data, ref.url = _data(record), record.url
        ref.last_synced_at = get_datetime_utc()
        filled = await fill_missing(session, asset, record)
        if filled:
            report.add("asset", f"{asset.name}: {', '.join(filled)}", "updated")
            session.add(
                AssetEvent(
                    asset_id=asset.id,
                    kind="note",
                    note=f"Filled in {', '.join(filled)} from {text} {record.name}",
                    source="user",
                    actor_id=user.id,
                )
            )
        else:
            report.add("asset", asset.name, "unchanged")
    await session.flush()
    return await _finish(
        session, report, dry_run, user, "assets.link.sync",
        f"{system or 'all inventories'} sync",
    )  # fmt: skip


# Creating assets and services from external objects


async def _ancestors(session: AsyncSession, location: Location) -> list[str]:
    names: list[str] = []
    parent = location.parent_id
    for _ in range(50):
        if parent is None:
            break
        item = await session.get(Location, parent)
        if item is None:
            break
        names.insert(0, item.name.lower())
        parent = item.parent_id
    return names


def _in_order(wanted: list[str], names: list[str]) -> bool:
    """All `wanted` names appear in `names` in this order (gaps allowed)."""
    position = 0
    for name in names:
        if position < len(wanted) and name == wanted[position]:
            position += 1
    return position == len(wanted)


async def find_location(session: AsyncSession, path: list[str]) -> uuid.UUID | None:
    """The local location matching an external path (e.g. site / rack): named
    like the innermost part, with the outer parts among its parents. Only a
    single match counts."""
    for depth in range(len(path), 0, -1):
        wanted = [part.lower() for part in path[:depth]]
        candidates = (
            await session.exec(
                select(Location).where(func.lower(Location.name) == wanted[-1])
            )
        ).all()
        found = [
            item
            for item in candidates
            if _in_order(wanted[:-1], await _ancestors(session, item))
        ]
        if len(found) == 1:
            return found[0].id
        if found:
            return None
    return None


async def _company(session: AsyncSession, name: str) -> uuid.UUID:
    """Manufacturer by name (case-insensitive), created when missing."""
    found = (
        await session.exec(
            select(Company).where(func.lower(Company.name) == name.strip().lower())
        )
    ).first()
    if found is not None:
        if "manufacturer" not in found.roles:
            found.roles = [*found.roles, "manufacturer"]
        return found.id
    company = Company(name=name.strip()[:128], roles=["manufacturer"])
    session.add(company)
    await session.flush()
    return company.id


async def _model(
    session: AsyncSession, type_id: uuid.UUID, name: str, manufacturer: uuid.UUID | None
) -> uuid.UUID:
    """Model of this type by name, created when missing."""
    found = (
        await session.exec(
            select(AssetModel).where(
                col(AssetModel.type_id) == type_id,
                func.lower(AssetModel.name) == name.strip().lower(),
            )
        )
    ).first()
    if found is not None:
        return found.id
    model = AssetModel(
        name=name.strip()[:128], type_id=type_id, manufacturer_id=manufacturer
    )
    session.add(model)
    await session.flush()
    return model.id


async def _create_asset(
    session: AsyncSession,
    item: InventoryRecord,
    type_id: uuid.UUID,
    location_id: uuid.UUID | None,
    user: User,
) -> uuid.UUID:
    from app.modules.assets import service as assets_service  # noqa: PLC0415

    if await session.get(AssetType, type_id) is None:
        raise DomainError(status_code=422, detail="Asset type does not exist")
    manufacturer = (
        await _company(session, item.manufacturer) if item.manufacturer else None
    )
    model = (
        await _model(session, type_id, item.model, manufacturer) if item.model else None
    )
    location = location_id or (
        await find_location(session, item.location_path) if item.location_path else None
    )
    notes = [
        f"{key}: {value}"
        for key, value in (
            ("Platform", item.platform),
            ("Address", item.address),
            ("Description", item.description),
        )
        if value
    ]
    hostname = item.hostname or (
        item.name if item.object_type == "virtual_machine" else None
    )
    asset = await assets_service.create_asset(
        session,
        AssetCreate(
            name=item.name[:128],
            type_id=type_id,
            model_id=model,
            manufacturer_id=None if model else manufacturer,
            location_id=location,
            serial_number=item.serial[:128] if item.serial else None,
            asset_tag=item.asset_tag[:64] if item.asset_tag else None,
            hostname=hostname[:255] if hostname else None,
            status=AssetStatus.IN_USE if item.active else AssetStatus.IN_STOCK,
            notes="\n".join(notes) or None,
        ),
        user,
    )
    return uuid.UUID(str(asset["id"]))


async def _host(
    session: AsyncSession, system: str, item: InventoryRecord
) -> AssetExternalRef | None:
    if not item.parent_object_type or not item.parent_external_id:
        return None
    return (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == system,
                col(AssetExternalRef.object_type) == item.parent_object_type,
                col(AssetExternalRef.external_id) == item.parent_external_id,
            )
        )
    ).first()


async def _create_service(
    session: AsyncSession, system: str, item: InventoryRecord, user: User
) -> tuple[uuid.UUID, str | None]:
    """Technical service, related "runs on" its host when the host is linked;
    returns the id and a note when it is not."""
    from app.modules.assets.links import free_key  # noqa: PLC0415

    ports = ", ".join(str(port) for port in item.ports)
    description = "\n".join(
        filter(None, (
            item.description,
            f"{(item.protocol or '').upper()} {ports}".strip() or None,
        ))
    )  # fmt: skip
    created = await cmdb.save_service(
        session,
        None,
        ServiceFields(
            key=await free_key(session, item.name),
            name=item.name[:255],
            kind="technical",
            description=description or None,
        ),
        user,
    )
    service_id = uuid.UUID(str(created["id"]))
    host = await _host(session, system, item)
    target = host.asset_id or host.service_id if host else None
    if host is None or target is None:
        where = item.location or "its host"
        return service_id, f"{item.name}: {where} is not linked, no relation added"
    values = (
        {"target_asset_id": host.asset_id}
        if host.asset_id
        else {"target_service_id": host.service_id}
    )
    try:
        await cmdb.check_duplicate(session, "runs_on", service_id, target)
        await cmdb.check_cycle(session, "runs_on", service_id, target)
    except DomainError as exc:
        return service_id, f"{item.name}: no relation ({exc.detail})"
    session.add(
        CiRelation(
            kind="runs_on",
            source_service_id=service_id,
            required=True,
            source=system,
            **values,
        )
    )
    await commit(session)
    return service_id, None


async def _existing(
    session: AsyncSession, system: str, object_type: str, external_id: str
) -> AssetExternalRef | None:
    return (
        await session.exec(
            select(AssetExternalRef).where(
                col(AssetExternalRef.system) == system,
                col(AssetExternalRef.object_type) == object_type,
                col(AssetExternalRef.external_id) == external_id,
            )
        )
    ).first()


async def _linked_name(
    session: AsyncSession, body: InventoryLinkRecord, external_id: str
) -> str:
    ref = await _existing(session, body.system, body.object_type, external_id)
    if ref is None:
        return "another item"
    names = await _target_names(session, [ref])
    return names.get(ref.asset_id or ref.service_id, "another item")


async def record(
    session: AsyncSession, body: InventoryLinkRecord, user: User
) -> dict[str, Any]:
    """Create assets or services from external objects and link them; each
    object on its own (one failing does not stop the others)."""
    source = await _source(session, body.system)
    _check_type(source, body.system, body.object_type)
    if body.location_id and await session.get(Location, body.location_id) is None:
        raise DomainError(status_code=422, detail="Location does not exist")
    created_ids: list[uuid.UUID] = []
    errors: list[dict[str, Any]] = []
    notes: list[str] = []
    for entry in body.items:
        name: str | None = None
        try:
            item = await source.get(body.object_type, entry.external_id)
            name = item.name
            if await _existing(
                session, body.system, body.object_type, entry.external_id
            ):
                raise DomainError(
                    status_code=409,
                    detail=f"Already linked to {await _linked_name(session, body, entry.external_id)}",
                )
            if body.object_type == "service":
                service_id, note = await _create_service(
                    session, body.system, item, user
                )
                if note:
                    notes.append(note)
                target = {"service_id": service_id}
            else:
                if entry.type_id is None:
                    raise DomainError(status_code=422, detail="Choose an asset type")
                target = {
                    "asset_id": await _create_asset(
                        session, item, entry.type_id, body.location_id, user
                    )
                }
            created_ids.append(
                (
                    await link(
                        session,
                        InventoryLinkCreate(
                            system=body.system,
                            object_type=body.object_type,
                            external_id=entry.external_id,
                            **target,
                        ),
                        user,
                    )
                ).id
            )
        except DomainError as exc:
            await session.rollback()
            errors.append({
                "external_id": entry.external_id, "name": name,
                "message": str(exc.detail),
            })  # fmt: skip
    # A rollback after a failure expires objects loaded before; read again.
    created = [
        ref
        for ref_id in created_ids
        if (ref := await session.get(AssetExternalRef, ref_id)) is not None
    ]
    return {"created": created, "errors": errors, "notes": notes}


# Master data


async def _catalog(session: AsyncSession, system: str) -> InventoryCatalog:
    integration = get_integration(system)
    if InventoryCatalog not in integration.capabilities:
        raise DomainError(
            status_code=422, detail=f"{integration.label} has no master data"
        )
    client = await integration.client(session)
    if client is None:
        raise DomainError(
            status_code=409, detail=f"{integration.label} is not configured"
        )
    catalog: InventoryCatalog = client
    return catalog


async def _local_paths(session: AsyncSession) -> set[str]:
    """Paths of all local locations, lower case ("home / office")."""
    rows = (await session.exec(select(Location))).all()
    by_id = {item.id: item for item in rows}
    paths: set[str] = set()
    for item in rows:
        parts: list[str] = []
        current: Location | None = item
        for _ in range(50):
            if current is None:
                break
            parts.insert(0, current.name.lower())
            current = by_id.get(current.parent_id) if current.parent_id else None
        paths.add(" / ".join(parts))
    return paths


async def master_preview(session: AsyncSession, system: str) -> dict[str, Any]:
    """Locations and manufacturers of the inventory, with their use there
    and whether they exist here, to choose what to import."""
    catalog = await _catalog(session, system)
    locations = await catalog.locations()
    manufacturers = await catalog.manufacturers()
    local = await _local_paths(session)
    companies = {
        company.name.lower(): company
        for company in (await session.exec(select(Company))).all()
    }
    return {
        "locations": [
            {
                "path": " / ".join(item.path),
                "kind": item.kind,
                "devices": item.devices,
                "exists": " / ".join(item.path).lower() in local,
            }
            for item in sorted(
                locations, key=lambda item: [p.lower() for p in item.path]
            )
        ],
        "manufacturers": [
            {
                **item.model_dump(),
                "exists": item.name.lower() in companies,
                "is_manufacturer": item.name.lower() in companies
                and "manufacturer" in companies[item.name.lower()].roles,
            }
            for item in manufacturers
        ],
    }


async def import_master_data(
    session: AsyncSession, body: InventoryMasterImport, user: User
) -> dict[str, Any]:
    """The chosen locations (by path; missing parents are created) and
    manufacturers (as companies with the manufacturer role); existing ones
    are kept. Dry run by default."""
    catalog = await _catalog(session, body.system)
    kinds = {
        " / ".join(item.path).lower(): item.kind for item in await catalog.locations()
    }
    report = Report()
    seen: set[str] = set()
    for text in sorted(body.locations, key=lambda item: len(split_path(item))):
        path = split_path(text)
        parent: uuid.UUID | None = None
        for depth, part in enumerate(path):
            key = " / ".join(path[: depth + 1])
            found = await _child(session, parent, part)
            if found is None:
                found = Location(
                    name=part[:128],
                    parent_id=parent,
                    kind=LOCATION_KIND.get(kinds.get(key.lower(), ""), "other"),
                )
                session.add(found)
                await session.flush()
                report.add("location", key, "created")
            elif depth == len(path) - 1 and key.lower() not in seen:
                report.add("location", key, "unchanged")
            seen.add(key.lower())
            parent = found.id
    for name in dict.fromkeys(
        item.strip() for item in body.manufacturers if item.strip()
    ):
        company = (
            await session.exec(
                select(Company).where(func.lower(Company.name) == name.lower())
            )
        ).first()
        if company is None:
            session.add(Company(name=name[:128], roles=["manufacturer"]))
            report.add("company", name, "created")
        elif "manufacturer" not in company.roles:
            company.roles = [*company.roles, "manufacturer"]
            report.add("company", name, "updated")
        else:
            report.add("company", name, "unchanged")
    await session.flush()
    return await _finish(
        session, report, body.dry_run, user, "assets.import.inventory",
        f"{body.system} master data",
    )  # fmt: skip

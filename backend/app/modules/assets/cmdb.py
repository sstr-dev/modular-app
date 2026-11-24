"""Services and relations between configuration items (CMDB).

A relation reads "source <kind> target" ("Paperless runs_on Unraid"). For
most kinds the source depends on the target; `part_of` and `member_of` point
the other way (the business service depends on its parts, the cluster on its
members). Impact analysis walks from an item to everything that depends on it
("up"), dependency analysis to everything it depends on ("down"), both as
recursive SQL with a depth limit. Cycles are refused when a relation is saved.
"""

import uuid
from typing import Any, Literal, NamedTuple

from sqlalchemy import Uuid, case, literal, or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.assets import attachments
from app.modules.assets.fields import validate_values
from app.modules.assets.models import (
    Asset,
    AssetType,
    CiRelation,
    Person,
    Service,
    SoftwareProduct,
)
from app.modules.assets.schemas import RelationCreate, RelationFields, ServiceFields
from app.modules.assets.service import field_definitions
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User


class Kind(NamedTuple):
    label: str
    #: "source" when the source depends on the target, else "target".
    dependent: Literal["source", "target"]
    required: bool


KINDS: dict[str, Kind] = {
    "runs_on": Kind("runs on", "source", True),
    "depends_on": Kind("depends on", "source", True),
    "connected_to": Kind("is connected to", "source", True),
    "routes_through": Kind("routes through", "source", True),
    "powered_by": Kind("is powered by", "source", True),
    "backed_up_by": Kind("is backed up by", "source", False),
    "part_of": Kind("is part of", "target", True),
    "member_of": Kind("is member of", "target", False),
}
REVERSED = [kind for kind, spec in KINDS.items() if spec.dependent == "target"]
MAX_DEPTH = 25
MAX_NODES = 1000
MAX_RELATIONS = 5000
Direction = Literal["up", "down", "both"]

_SOURCE = func.coalesce(CiRelation.source_asset_id, CiRelation.source_service_id)
_TARGET = func.coalesce(CiRelation.target_asset_id, CiRelation.target_service_id)
_REVERSED = col(CiRelation.kind).in_(REVERSED)
DEPENDENT = case((_REVERSED, _TARGET), else_=_SOURCE)
DEPENDENCY = case((_REVERSED, _SOURCE), else_=_TARGET)


def _ends(relation: CiRelation) -> tuple[uuid.UUID, uuid.UUID]:
    source = relation.source_asset_id or relation.source_service_id
    target = relation.target_asset_id or relation.target_service_id
    assert source and target
    return source, target


def _dependent(relation: CiRelation) -> uuid.UUID:
    source, target = _ends(relation)
    return source if KINDS[relation.kind].dependent == "source" else target


# Graph walks


async def walk(
    session: AsyncSession,
    start: uuid.UUID,
    direction: Literal["up", "down"],
    *,
    depth: int = MAX_DEPTH,
    required_only: bool = False,
    exclude: uuid.UUID | None = None,
) -> dict[uuid.UUID, int]:
    """Items reachable from `start` with their smallest distance (start: 0).

    "up" follows relations to the items depending on `start` (impact),
    "down" to the items `start` depends on.
    """
    here, there = (DEPENDENCY, DEPENDENT) if direction == "up" else (
        DEPENDENT, DEPENDENCY,
    )  # fmt: skip
    seed = select(literal(start, Uuid()).label("node"), literal(0).label("depth")).cte(
        "walk", recursive=True
    )
    conditions: list[Any] = [seed.c.depth < depth]
    if required_only:
        conditions.append(col(CiRelation.required).is_(True))
    if exclude:
        conditions.append(col(CiRelation.id) != exclude)
    step = (
        select(there.label("node"), (seed.c.depth + 1).label("depth"))
        .select_from(CiRelation)
        .join(seed, here == seed.c.node)
        .where(*conditions)
    )
    walked = seed.union(step)
    rows = (
        await session.exec(
            select(walked.c.node, func.min(walked.c.depth))
            .group_by(walked.c.node)
            .limit(MAX_NODES + 1)
        )
    ).all()
    return {uuid.UUID(str(node)): int(distance) for node, distance in rows}


async def _refs(
    session: AsyncSession, ids: set[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Display data of assets and services by id."""
    if not ids:
        return {}
    refs: dict[uuid.UUID, dict[str, Any]] = {}
    assets = await session.exec(
        select(Asset.id, Asset.name, AssetType.name, Asset.status)
        .join(AssetType, col(AssetType.id) == Asset.type_id)
        .where(col(Asset.id).in_(ids))
    )
    for item_id, name, type_name, status in assets.all():
        refs[item_id] = {
            "id": item_id, "type": "asset", "name": name, "detail": type_name,
            "status": status, "criticality": None,
        }  # fmt: skip
    columns: list[Any] = [
        Service.id, Service.name, Service.kind, Service.status,
        Service.criticality, Service.environment,
    ]  # fmt: skip
    services = await session.exec(
        Select[*tuple[Any, ...]](*columns).where(col(Service.id).in_(ids))
    )
    for item_id, name, kind, status, criticality, environment in services.all():
        refs[item_id] = {
            "id": item_id, "type": "service", "name": name,
            "detail": kind if environment == "prod" else f"{kind} · {environment}",
            "status": status, "criticality": criticality,
            "environment": environment,
        }  # fmt: skip
    return refs


def _relation_public(
    relation: CiRelation, refs: dict[uuid.UUID, dict[str, Any]]
) -> dict[str, Any]:
    source, target = _ends(relation)
    return {
        "id": relation.id,
        "kind": relation.kind,
        "source": refs[source],
        "target": refs[target],
        "required": relation.required,
        "note": relation.note,
        "origin": relation.source,
        "dependent_id": _dependent(relation),
        "created_at": relation.created_at,
    }


def _touching(item_id: uuid.UUID) -> Any:
    return or_(
        col(CiRelation.source_asset_id) == item_id,
        col(CiRelation.source_service_id) == item_id,
        col(CiRelation.target_asset_id) == item_id,
        col(CiRelation.target_service_id) == item_id,
    )


async def _public_relations(
    session: AsyncSession, relations: list[CiRelation]
) -> list[dict[str, Any]]:
    ids = {end for relation in relations for end in _ends(relation)}
    refs = await _refs(session, ids)
    order = list(KINDS)
    relations.sort(key=lambda item: (order.index(item.kind), str(item.id)))
    return [_relation_public(relation, refs) for relation in relations]


async def list_relations(session: AsyncSession, item_id: uuid.UUID) -> dict[str, Any]:
    relations = list(
        (
            await session.exec(
                select(CiRelation).where(_touching(item_id)).limit(MAX_RELATIONS)
            )
        ).all()
    )
    return {
        "data": await _public_relations(session, relations),
        "count": len(relations),
    }


async def _focus_exists(session: AsyncSession, item_id: uuid.UUID) -> None:
    if (
        await session.get(Asset, item_id) is None
        and await session.get(Service, item_id) is None
    ):
        raise DomainError(status_code=404, detail="Asset or service not found")


async def graph(
    session: AsyncSession,
    focus: uuid.UUID | None = None,
    direction: Direction = "both",
    depth: int = MAX_DEPTH,
) -> dict[str, Any]:
    """Whole CMDB graph, or the items around `focus` with impact data.

    Without a focus: every service and every asset with a relation. With a
    focus, each node carries its distance and whether it is reached through
    required relations only (`hard`).
    """
    if focus is None:
        relations = list(
            (await session.exec(select(CiRelation).limit(MAX_RELATIONS + 1))).all()
        )
        truncated = len(relations) > MAX_RELATIONS
        relations = relations[:MAX_RELATIONS]
        service_ids = (
            await session.exec(select(Service.id).limit(MAX_NODES + 1))
        ).all()
        ids = set(service_ids) | {end for item in relations for end in _ends(item)}
        truncated = truncated or len(ids) > MAX_NODES
        refs = await _refs(session, ids)
        nodes = sorted(refs.values(), key=lambda node: node["name"].lower())
        return {
            "nodes": nodes[:MAX_NODES],
            "relations": [_relation_public(item, refs) for item in relations],
            "truncated": truncated,
        }
    await _focus_exists(session, focus)
    reached: dict[uuid.UUID, int] = {focus: 0}
    hard: set[uuid.UUID] = {focus}
    for side in ("up", "down") if direction == "both" else (direction,):
        for node, distance in (await walk(session, focus, side, depth=depth)).items():
            reached.setdefault(node, distance)
        hard |= set(await walk(session, focus, side, depth=depth, required_only=True))
    truncated = len(reached) > MAX_NODES
    ids = set(list(reached)[:MAX_NODES])
    relations = list(
        (
            await session.exec(
                select(CiRelation)
                .where(DEPENDENT.in_(ids), DEPENDENCY.in_(ids))
                .limit(MAX_RELATIONS)
            )
        ).all()
    )
    refs = await _refs(session, ids)
    nodes = [
        {**refs[node], "depth": reached[node], "hard": node in hard}
        for node in ids
        if node in refs
    ]
    nodes.sort(key=lambda node: (node["depth"], node["name"].lower()))
    return {
        "nodes": nodes,
        "relations": [_relation_public(item, refs) for item in relations],
        "truncated": truncated,
    }


# Relations


async def _check_end(
    session: AsyncSession, asset_id: uuid.UUID | None, service_id: uuid.UUID | None
) -> uuid.UUID:
    if asset_id is not None:
        if await session.get(Asset, asset_id) is None:
            raise DomainError(status_code=422, detail="Asset does not exist")
        return asset_id
    assert service_id is not None
    if await session.get(Service, service_id) is None:
        raise DomainError(status_code=422, detail="Service does not exist")
    return service_id


async def check_cycle(
    session: AsyncSession,
    kind: str,
    source: uuid.UUID,
    target: uuid.UUID,
    exclude: uuid.UUID | None = None,
) -> None:
    if source == target:
        raise DomainError(status_code=422, detail="An item cannot relate to itself")
    dependent, dependency = (
        (source, target) if KINDS[kind].dependent == "source" else (target, source)
    )
    below = await walk(session, dependency, "down", exclude=exclude)
    if dependent in below:
        raise DomainError(
            status_code=409,
            detail="This relation would create a cycle: the other item already "
            "depends on this one",
        )


async def check_duplicate(
    session: AsyncSession,
    kind: str,
    source: uuid.UUID,
    target: uuid.UUID,
    exclude: uuid.UUID | None = None,
) -> None:
    conditions: list[Any] = [
        col(CiRelation.kind) == kind, _SOURCE == source, _TARGET == target,
    ]  # fmt: skip
    if exclude:
        conditions.append(col(CiRelation.id) != exclude)
    if (await session.exec(select(CiRelation.id).where(*conditions))).first():
        raise DomainError(status_code=409, detail="This relation already exists")


async def _describe(session: AsyncSession, relation: CiRelation) -> str:
    source, target = _ends(relation)
    refs = await _refs(session, {source, target})
    return f"{refs[source]['name']} {KINDS[relation.kind].label} {refs[target]['name']}"


async def get_relation(session: AsyncSession, relation_id: uuid.UUID) -> dict[str, Any]:
    relation = await session.get(CiRelation, relation_id)
    if relation is None:
        raise DomainError(status_code=404, detail="Relation not found")
    return (await _public_relations(session, [relation]))[0]


async def create_relation(
    session: AsyncSession, body: RelationCreate, actor: User
) -> dict[str, Any]:
    source = await _check_end(session, body.source_asset_id, body.source_service_id)
    target = await _check_end(session, body.target_asset_id, body.target_service_id)
    await check_duplicate(session, body.kind, source, target)
    await check_cycle(session, body.kind, source, target)
    relation = CiRelation(
        **body.model_dump(exclude={"required"}),
        required=KINDS[body.kind].required if body.required is None else body.required,
    )
    session.add(relation)
    await session.flush()
    await write_audit_log(
        session,
        actor.email,
        "assets.relation.create",
        message=await _describe(session, relation),
    )
    await commit(session)
    return await get_relation(session, relation.id)


async def update_relation(
    session: AsyncSession, relation_id: uuid.UUID, body: RelationFields
) -> dict[str, Any]:
    relation = await session.get(CiRelation, relation_id)
    if relation is None:
        raise DomainError(status_code=404, detail="Relation not found")
    if body.kind != relation.kind:
        source, target = _ends(relation)
        await check_duplicate(session, body.kind, source, target, relation.id)
        await check_cycle(session, body.kind, source, target, relation.id)
    relation.kind = body.kind
    relation.required = (
        KINDS[body.kind].required if body.required is None else body.required
    )
    relation.note = body.note
    await commit(session)
    return await get_relation(session, relation_id)


async def delete_relation(
    session: AsyncSession, relation_id: uuid.UUID, actor: User
) -> None:
    relation = await session.get(CiRelation, relation_id)
    if relation is None:
        raise DomainError(status_code=404, detail="Relation not found")
    message = await _describe(session, relation)
    await session.delete(relation)
    await write_audit_log(
        session, actor.email, "assets.relation.delete", message=message
    )
    await commit(session)


# Services


def _relation_count() -> Any:
    return (
        select(func.count())
        .select_from(CiRelation)
        .where(
            or_(
                col(CiRelation.source_service_id) == Service.id,
                col(CiRelation.target_service_id) == Service.id,
            )
        )
        .scalar_subquery()
    )


def _service_statement() -> Any:
    return (
        select(Service, Person.display_name, SoftwareProduct.name, _relation_count())
        .outerjoin(Person, col(Person.id) == Service.owner_person_id)
        .outerjoin(
            SoftwareProduct, col(SoftwareProduct.id) == Service.software_product_id
        )
    )


def _service_public(row: Any) -> dict[str, Any]:
    service, owner, product, relations = row
    return {
        **service.model_dump(),
        "owner_name": owner,
        "product_name": product,
        "relation_count": relations,
    }


async def list_services(
    session: AsyncSession,
    *,
    q: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    environment: str | None = None,
    owner_person_id: uuid.UUID | None = None,
    catalog: bool | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    conditions: list[Any] = []
    if q:
        pattern = f"%{q.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(Service.name).like(pattern),
                func.lower(Service.key).like(pattern),
                func.lower(func.coalesce(Service.container_name, "")).like(pattern),
            )
        )
    for column, value in (
        (Service.kind, kind),
        (Service.status, status),
        (Service.environment, environment),
        (Service.owner_person_id, owner_person_id),
        (Service.catalog_visible, catalog),
    ):
        if value is not None:
            conditions.append(col(column) == value)
    total = (
        await session.exec(select(func.count()).select_from(Service).where(*conditions))
    ).one()
    rows = (
        await session.exec(
            _service_statement()
            .where(*conditions)
            .order_by(func.lower(Service.name), col(Service.environment))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": [_service_public(row) for row in rows], "count": total}


async def get_service(session: AsyncSession, service_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.exec(_service_statement().where(col(Service.id) == service_id))
    ).first()
    if row is None:
        raise DomainError(status_code=404, detail="Service not found")
    return _service_public(row)


async def save_service(
    session: AsyncSession,
    service_id: uuid.UUID | None,
    body: ServiceFields,
    actor: User,
) -> dict[str, Any]:
    service = await session.get(Service, service_id) if service_id else None
    if service_id and service is None:
        raise DomainError(status_code=404, detail="Service not found")
    for model, item_id, label in (
        (Person, body.owner_person_id, "Owner"),
        (SoftwareProduct, body.software_product_id, "Product"),
    ):
        if item_id is not None and await session.get(model, item_id) is None:
            raise DomainError(status_code=422, detail=f"{label} does not exist")
    clash = select(Service.id).where(
        col(Service.key) == body.key, col(Service.environment) == body.environment
    )
    if service is not None:
        clash = clash.where(col(Service.id) != service.id)
    if (await session.exec(clash)).first():
        raise DomainError(
            status_code=409,
            detail=f"A service with key {body.key} exists in {body.environment}",
        )
    values = body.model_dump()
    values["extra_fields"] = validate_values(
        await field_definitions(session, "service"), body.extra_fields
    )
    if service is None:
        service = Service(**values)
        session.add(service)
        await write_audit_log(
            session, actor.email, "assets.service.create", message=body.name
        )
    else:
        for key, value in values.items():
            setattr(service, key, value)
        service.updated_at = get_datetime_utc()
    await commit(session)
    return await get_service(session, service.id)


async def delete_service(
    session: AsyncSession, service_id: uuid.UUID, actor: User
) -> None:
    service = await session.get(Service, service_id)
    if service is None:
        raise DomainError(status_code=404, detail="Service not found")
    orphans = await attachments.collect_orphans(session, "service", service_id)
    await session.delete(service)
    await write_audit_log(
        session, actor.email, "assets.service.delete", message=service.name
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


async def catalog(session: AsyncSession, q: str | None = None) -> dict[str, Any]:
    """Catalog services for every signed-in user (not retired)."""
    conditions: list[Any] = [
        col(Service.catalog_visible).is_(True), col(Service.status) != "retired",
    ]  # fmt: skip
    if q:
        pattern = f"%{q.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(Service.name).like(pattern),
                func.lower(func.coalesce(Service.description, "")).like(pattern),
            )
        )
    rows = (
        await session.exec(
            select(Service, Person.display_name, Person.email)
            .outerjoin(Person, col(Person.id) == Service.owner_person_id)
            .where(*conditions)
            .order_by(
                func.lower(func.coalesce(Service.catalog_category, "~")),
                func.lower(Service.name),
            )
            .limit(500)
        )
    ).all()
    return {
        "data": [
            {**service.model_dump(), "owner_name": name, "owner_email": email}
            for service, name, email in rows
        ],
        "count": len(rows),
    }

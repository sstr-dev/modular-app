"""Consumables: articles, stock per location and movements.

Every change of stock is a movement (receipt, issue, count correction,
transfer) written in the same transaction as the stock row, so the history
explains every number. When the total over all locations drops below
`min_stock`, `assets.consumable_low` is published once; the flag resets when
stock recovers.
"""

import uuid
from typing import Any

from sqlalchemy.orm import aliased
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from app.core import domain_events
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.assets import attachments
from app.modules.assets.fields import validate_values
from app.modules.assets.models import (
    Asset,
    Company,
    ConsumableItem,
    ConsumableMovement,
    ConsumableStock,
    Location,
    Person,
)
from app.modules.assets.schemas import ConsumableFields, MovementCreate
from app.modules.assets.service import field_definitions
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User


async def _require(session: AsyncSession, model: Any, item_id: Any, label: str) -> None:
    if item_id is not None and await session.get(model, item_id) is None:
        raise DomainError(status_code=422, detail=f"{label} does not exist")


def _totals() -> Any:
    return (
        select(
            ConsumableStock.item_id, func.sum(ConsumableStock.quantity).label("total")
        )
        .group_by(col(ConsumableStock.item_id))
        .subquery()
    )


async def _stock(
    session: AsyncSession, item_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    rows = (
        await session.exec(
            select(ConsumableStock, Location.name)
            .join(Location, col(Location.id) == ConsumableStock.location_id)
            .where(col(ConsumableStock.item_id).in_(item_ids))
            .order_by(func.lower(Location.name))
        )
    ).all()
    result: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for stock, name in rows:
        result.setdefault(stock.item_id, []).append(
            {
                "location_id": stock.location_id,
                "location_name": name,
                "quantity": stock.quantity,
            }
        )
    return result


def _public(
    item: ConsumableItem, maker: str | None, total: int, stock: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        **item.model_dump(),
        "unit_price": float(item.unit_price) if item.unit_price is not None else None,
        "manufacturer_name": maker,
        "total": total,
        "low": item.min_stock is not None and total < item.min_stock,
        "stock": stock,
    }


async def list_items(
    session: AsyncSession,
    *,
    q: str | None = None,
    category: str | None = None,
    location_id: uuid.UUID | None = None,
    low: bool = False,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    totals = _totals()
    total = func.coalesce(totals.c.total, 0)
    conditions: list[Any] = []
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            func.lower(ConsumableItem.name).like(pattern)
            | func.lower(func.coalesce(ConsumableItem.part_number, "")).like(pattern)
        )
    if category:
        conditions.append(col(ConsumableItem.category) == category)
    if location_id:
        conditions.append(
            col(ConsumableItem.id).in_(
                select(ConsumableStock.item_id).where(
                    col(ConsumableStock.location_id) == location_id,
                    col(ConsumableStock.quantity) > 0,
                )
            )
        )
    if low:
        conditions.append(col(ConsumableItem.min_stock).is_not(None))
        conditions.append(total < col(ConsumableItem.min_stock))
    statement = (
        select(ConsumableItem, Company.name, total)
        .outerjoin(Company, col(Company.id) == ConsumableItem.manufacturer_id)
        .outerjoin(totals, totals.c.item_id == ConsumableItem.id)
        .where(*conditions)
    )
    count = (
        await session.exec(select(func.count()).select_from(statement.subquery()))
    ).one()
    rows = (
        await session.exec(
            statement.order_by(func.lower(ConsumableItem.name), col(ConsumableItem.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    stock = await _stock(session, [item.id for item, _, _ in rows])
    return {
        "data": [
            _public(item, maker, int(n), stock.get(item.id, []))
            for item, maker, n in rows
        ],
        "count": count,
    }


async def get_item(session: AsyncSession, item_id: uuid.UUID) -> dict[str, Any]:
    item = await session.get(ConsumableItem, item_id)
    if item is None:
        raise DomainError(status_code=404, detail="Consumable not found")
    maker = (
        await session.get(Company, item.manufacturer_id)
        if item.manufacturer_id
        else None
    )
    stock = (await _stock(session, [item_id])).get(item_id, [])
    return _public(
        item, maker.name if maker else None, sum(s["quantity"] for s in stock), stock
    )


async def categories(session: AsyncSession) -> list[str]:
    rows = (
        await session.exec(
            select(ConsumableItem.category)
            .where(col(ConsumableItem.category).is_not(None))
            .distinct()
            .order_by(col(ConsumableItem.category))
        )
    ).all()
    return [row for row in rows if row]


async def save_item(
    session: AsyncSession, item_id: uuid.UUID | None, body: ConsumableFields
) -> dict[str, Any]:
    await _require(session, Company, body.manufacturer_id, "Manufacturer")
    await _require(session, Company, body.supplier_id, "Supplier")
    item = await session.get(ConsumableItem, item_id) if item_id else None
    if item_id and item is None:
        raise DomainError(status_code=404, detail="Consumable not found")
    values = body.model_dump()
    values["compatible_model_ids"] = [str(item) for item in body.compatible_model_ids]
    values["extra_fields"] = validate_values(
        await field_definitions(session, "consumable_item"), body.extra_fields
    )
    if item is None:
        item = ConsumableItem(**values)
        session.add(item)
    else:
        for key, value in values.items():
            setattr(item, key, value)
        item.updated_at = get_datetime_utc()
    await commit(session)
    if item_id:
        # New articles start empty; warn only after stock or minimum changed.
        await _check_low(session, item)
    return await get_item(session, item.id)


async def delete_item(session: AsyncSession, item_id: uuid.UUID, actor: User) -> None:
    item = await session.get(ConsumableItem, item_id)
    if item is None:
        raise DomainError(status_code=404, detail="Consumable not found")
    orphans = await attachments.collect_orphans(session, "consumable", item_id)
    await session.delete(item)
    await write_audit_log(
        session, actor.email, "assets.consumable.delete", message=item.name
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


async def _row(
    session: AsyncSession, item_id: uuid.UUID, location_id: uuid.UUID
) -> ConsumableStock:
    stock = (
        await session.exec(
            select(ConsumableStock).where(
                col(ConsumableStock.item_id) == item_id,
                col(ConsumableStock.location_id) == location_id,
            )
        )
    ).first()
    if stock is None:
        stock = ConsumableStock(item_id=item_id, location_id=location_id, quantity=0)
        session.add(stock)
    return stock


async def _check_low(session: AsyncSession, item: ConsumableItem) -> None:
    """Publish the low-stock event once; reset when stock is sufficient."""
    total = (
        await session.exec(
            select(func.coalesce(func.sum(ConsumableStock.quantity), 0)).where(
                col(ConsumableStock.item_id) == item.id
            )
        )
    ).one()
    low = item.min_stock is not None and total < item.min_stock
    if low and not item.low_notified:
        item.low_notified = True
        await commit(session)
        await domain_events.publish(
            session,
            "assets.consumable_low",
            domain_events.AssetReminder(
                subject_id=item.id,
                title=item.name,
                detail=f"{total} {item.unit} left (minimum {item.min_stock})",
            ),
        )
    elif not low and item.low_notified:
        item.low_notified = False
        await commit(session)


async def move(
    session: AsyncSession, item_id: uuid.UUID, body: MovementCreate, actor: User
) -> dict[str, Any]:
    item = await session.get(ConsumableItem, item_id)
    if item is None:
        raise DomainError(status_code=404, detail="Consumable not found")
    await _require(session, Location, body.location_id, "Location")
    await _require(session, Location, body.to_location_id, "Target location")
    await _require(session, Person, body.person_id, "Person")
    await _require(session, Asset, body.asset_id, "Asset")
    stock = await _row(session, item_id, body.location_id)
    if body.kind == "adjust":
        delta = body.quantity - stock.quantity
    elif body.kind == "receipt":
        delta = body.quantity
    else:
        delta = -body.quantity
    if body.kind in ("issue", "transfer") and body.quantity == 0:
        raise DomainError(status_code=422, detail="Quantity must be at least 1")
    if body.kind == "receipt" and body.quantity == 0:
        raise DomainError(status_code=422, detail="Quantity must be at least 1")
    if stock.quantity + delta < 0:
        raise DomainError(
            status_code=409,
            detail=f"Only {stock.quantity} {item.unit} in stock at this location",
        )
    if body.kind == "transfer":
        if not body.to_location_id or body.to_location_id == body.location_id:
            raise DomainError(
                status_code=422, detail="Choose another location to transfer to"
            )
        target = await _row(session, item_id, body.to_location_id)
        target.quantity += body.quantity
    stock.quantity += delta
    session.add(
        ConsumableMovement(
            item_id=item_id,
            kind=body.kind,
            location_id=body.location_id,
            to_location_id=body.to_location_id if body.kind == "transfer" else None,
            quantity_delta=delta,
            person_id=body.person_id,
            asset_id=body.asset_id,
            actor_id=actor.id,
            note=body.note,
        )
    )
    await commit(session)
    await _check_low(session, item)
    return await get_item(session, item_id)


async def list_movements(
    session: AsyncSession, item_id: uuid.UUID, skip: int, limit: int
) -> dict[str, Any]:
    if await session.get(ConsumableItem, item_id) is None:
        raise DomainError(status_code=404, detail="Consumable not found")
    source = aliased(Location)
    target = aliased(Location)
    condition = col(ConsumableMovement.item_id) == item_id
    total = (
        await session.exec(
            select(func.count()).select_from(ConsumableMovement).where(condition)
        )
    ).one()
    columns: list[Any] = [
        ConsumableMovement,
        source.name,
        target.name,
        Person.display_name,
        Asset.name,
        func.coalesce(User.full_name, User.email),
    ]
    rows = (
        await session.exec(
            Select[*tuple[Any, ...]](*columns)
            .outerjoin(source, col(source.id) == ConsumableMovement.location_id)
            .outerjoin(target, col(target.id) == ConsumableMovement.to_location_id)
            .outerjoin(Person, col(Person.id) == ConsumableMovement.person_id)
            .outerjoin(Asset, col(Asset.id) == ConsumableMovement.asset_id)
            .outerjoin(User, col(User.id) == ConsumableMovement.actor_id)
            .where(condition)
            .order_by(col(ConsumableMovement.occurred_at).desc())
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {
        "data": [
            {
                **movement.model_dump(),
                "location_name": location,
                "to_location_name": to_location,
                "person_name": person,
                "asset_name": asset,
                "actor_name": actor,
            }
            for movement, location, to_location, person, asset, actor in rows
        ],
        "count": total,
    }

"""Asset management services; routers and import/export call these."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, func, or_
from sqlalchemy.orm import aliased
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.models import ORMModel
from app.modules.assets import attachments
from app.modules.assets.fields import check_definitions, validate_values
from app.modules.assets.lifecycle import AssetStatus, allowed
from app.modules.assets.models import (
    Asset,
    AssetEvent,
    AssetImage,
    AssetModel,
    AssetType,
    Company,
    ConsumableItem,
    ConsumableStock,
    Contract,
    CustomFieldSet,
    Location,
    Person,
    SoftwareLicense,
    SoftwareProduct,
)
from app.modules.assets.schemas import (
    AssetCreate,
    AssetModelFields,
    AssetSort,
    AssetTypeFields,
    AssetUpdate,
    CompanyFields,
    FieldSetEntity,
    FieldSetUpdate,
    LocationFields,
    PersonFields,
    StatusChange,
)
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User

MAX_LOCATIONS = 5000
MAX_DEPTH = 64


# Helpers


async def _get[M: ORMModel](
    session: AsyncSession, model: type[M], item_id: uuid.UUID, label: str
) -> M:
    item = await session.get(model, item_id)
    if item is None:
        raise DomainError(status_code=404, detail=f"{label} not found")
    return item


async def _require(
    session: AsyncSession,
    model: type[ORMModel],
    item_id: uuid.UUID | None,
    label: str,
) -> None:
    """Referenced rows must exist; a missing one is a client error."""
    if item_id is not None and await session.get(model, item_id) is None:
        raise DomainError(status_code=422, detail=f"{label} does not exist")


async def _count(session: AsyncSession, column: Any, value: uuid.UUID) -> int:
    """Rows whose `column` references `value` (for in-use checks)."""
    statement = select(func.count()).select_from(column.class_).where(column == value)
    return (await session.exec(statement)).one()


def _in_use(label: str, count: int, what: str) -> None:
    if count:
        raise DomainError(
            status_code=409, detail=f"{label} is still used by {count} {what}"
        )


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _apply(item: ORMModel, values: dict[str, Any]) -> dict[str, list[Any]]:
    """Set attributes and return the changes as {field: [old, new]}."""
    changes: dict[str, list[Any]] = {}
    for key, value in values.items():
        old = getattr(item, key)
        if isinstance(old, Decimal) and value is not None:
            value = Decimal(value)
        if old != value:
            changes[key] = [_plain(old), _plain(value)]
            setattr(item, key, value)
    if changes and hasattr(item, "updated_at"):
        item.updated_at = get_datetime_utc()
    return changes


def _search(term: str | None, *columns: Any) -> ColumnElement[bool] | None:
    if not term:
        return None
    pattern = f"%{term.strip().lower()}%"
    return or_(*(func.lower(column).like(pattern) for column in columns))


# Custom field sets


async def field_definitions(
    session: AsyncSession, entity: FieldSetEntity
) -> list[dict[str, Any]]:
    row = (
        await session.exec(
            select(CustomFieldSet).where(CustomFieldSet.entity == entity)
        )
    ).first()
    return row.field_definitions if row else []


async def update_field_set(
    session: AsyncSession, entity: FieldSetEntity, body: FieldSetUpdate, actor: User
) -> dict[str, Any]:
    definitions = check_definitions(body.field_definitions)
    row = (
        await session.exec(
            select(CustomFieldSet).where(CustomFieldSet.entity == entity)
        )
    ).first()
    if row is None:
        row = CustomFieldSet(entity=entity)
        session.add(row)
    row.field_definitions = definitions
    row.updated_at = get_datetime_utc()
    await write_audit_log(
        session, actor.email, "assets.field_set.update", message=f"Entity: {entity}"
    )
    await commit(session)
    return {"entity": entity, "field_definitions": definitions}


async def _extra(
    session: AsyncSession, entity: FieldSetEntity, values: dict[str, Any]
) -> dict[str, Any]:
    return validate_values(await field_definitions(session, entity), values)


# Locations


async def list_locations(session: AsyncSession) -> dict[str, Any]:
    counts = (
        select(Asset.location_id, func.count().label("assets"))
        .group_by(col(Asset.location_id))
        .subquery()
    )
    statement = (
        select(Location, func.coalesce(counts.c.assets, 0))
        .outerjoin(counts, counts.c.location_id == Location.id)
        .order_by(func.lower(Location.name))
        .limit(MAX_LOCATIONS)
    )
    rows = (await session.exec(statement)).all()
    data = [{**row.model_dump(), "asset_count": assets} for row, assets in rows]
    return {"data": data, "count": len(data)}


async def _check_location_parent(
    session: AsyncSession, location_id: uuid.UUID | None, parent_id: uuid.UUID | None
) -> None:
    current = parent_id
    for _ in range(MAX_DEPTH):
        if current is None:
            return
        if current == location_id:
            raise DomainError(
                status_code=422, detail="A location cannot be inside itself"
            )
        parent = await session.get(Location, current)
        if parent is None:
            raise DomainError(status_code=422, detail="Parent location does not exist")
        current = parent.parent_id
    raise DomainError(status_code=422, detail="Location tree is too deep")


async def _location_values(
    session: AsyncSession, location_id: uuid.UUID | None, body: LocationFields
) -> dict[str, Any]:
    await _check_location_parent(session, location_id, body.parent_id)
    await _require(session, Company, body.company_id, "Company")
    duplicate = (
        await session.exec(
            select(Location.id).where(
                Location.parent_id == body.parent_id
                if body.parent_id
                else col(Location.parent_id).is_(None),
                func.lower(Location.name) == body.name.lower(),
                Location.id != location_id,
            )
        )
    ).first()
    if duplicate:
        raise DomainError(
            status_code=409, detail="A location with this name already exists here"
        )
    values = body.model_dump()
    values["extra_fields"] = await _extra(session, "location", body.extra_fields)
    return values


async def create_location(session: AsyncSession, body: LocationFields) -> Location:
    location = Location(**await _location_values(session, None, body))
    session.add(location)
    await commit(session)
    await session.refresh(location)
    return location


async def update_location(
    session: AsyncSession, location_id: uuid.UUID, body: LocationFields
) -> Location:
    location = await _get(session, Location, location_id, "Location")
    _apply(location, await _location_values(session, location_id, body))
    await commit(session)
    await session.refresh(location)
    return location


async def delete_location(
    session: AsyncSession, location_id: uuid.UUID, actor: User
) -> None:
    location = await _get(session, Location, location_id, "Location")
    _in_use(
        "Location",
        await _count(session, Location.parent_id, location_id),
        "locations",
    )
    _in_use(
        "Location",
        await _count(session, Asset.location_id, location_id),
        "assets",
    )
    stocked = (
        await session.exec(
            select(func.count())
            .select_from(ConsumableStock)
            .where(
                col(ConsumableStock.location_id) == location_id,
                col(ConsumableStock.quantity) > 0,
            )
        )
    ).one()
    _in_use("Location", stocked, "consumables in stock")
    await session.delete(location)
    await write_audit_log(
        session, actor.email, "assets.location.delete", message=location.name
    )
    await commit(session)


# Companies


def _company_public(company: Company) -> dict[str, Any]:
    return {**company.model_dump(), "has_logo": company.logo_sha256 is not None}


async def list_companies(
    session: AsyncSession,
    q: str | None,
    role: str | None,
    skip: int,
    limit: int,
) -> dict[str, Any]:
    statement = select(Company)
    if (condition := _search(q, Company.name, Company.customer_number)) is not None:
        statement = statement.where(condition)
    rows = list(
        (await session.exec(statement.order_by(func.lower(Company.name)))).all()
    )
    if role:
        # Roles are a short JSON list; filtering here stays portable.
        rows = [row for row in rows if role in row.roles]
    return {
        "data": [_company_public(row) for row in rows[skip : skip + limit]],
        "count": len(rows),
    }


async def get_company(session: AsyncSession, company_id: uuid.UUID) -> dict[str, Any]:
    return _company_public(await _get(session, Company, company_id, "Company"))


async def _company_values(
    session: AsyncSession, company_id: uuid.UUID | None, body: CompanyFields
) -> dict[str, Any]:
    duplicate = (
        await session.exec(
            select(Company.id).where(
                func.lower(Company.name) == body.name.lower(), Company.id != company_id
            )
        )
    ).first()
    if duplicate:
        raise DomainError(status_code=409, detail="Company name already exists")
    values = body.model_dump(mode="json")
    values["roles"] = list(dict.fromkeys(body.roles))
    values["extra_fields"] = await _extra(session, "company", body.extra_fields)
    return values


async def create_company(session: AsyncSession, body: CompanyFields) -> dict[str, Any]:
    company = Company(**await _company_values(session, None, body))
    session.add(company)
    await commit(session)
    await session.refresh(company)
    return _company_public(company)


async def update_company(
    session: AsyncSession, company_id: uuid.UUID, body: CompanyFields
) -> dict[str, Any]:
    company = await _get(session, Company, company_id, "Company")
    _apply(company, await _company_values(session, company_id, body))
    await commit(session)
    await session.refresh(company)
    return _company_public(company)


async def delete_company(
    session: AsyncSession, company_id: uuid.UUID, actor: User
) -> None:
    company = await _get(session, Company, company_id, "Company")
    used = (
        await _count(session, AssetModel.manufacturer_id, company_id)
        + await _count(session, Asset.supplier_id, company_id)
        + await _count(session, Asset.manufacturer_id, company_id)
        + await _count(session, Person.company_id, company_id)
        + await _count(session, Location.company_id, company_id)
        + await _count(session, SoftwareProduct.manufacturer_id, company_id)
        + await _count(session, SoftwareLicense.supplier_id, company_id)
        + await _count(session, ConsumableItem.manufacturer_id, company_id)
        + await _count(session, ConsumableItem.supplier_id, company_id)
        + await _count(session, Contract.company_id, company_id)
    )
    _in_use("Company", used, "records (models, assets, contracts, …)")
    logo = company.logo_sha256
    await session.delete(company)
    await write_audit_log(
        session, actor.email, "assets.company.delete", message=company.name
    )
    await commit(session)
    if logo:
        await attachments.release_images(session, {logo})


# People


async def list_people(
    session: AsyncSession,
    q: str | None,
    active: bool | None,
    skip: int,
    limit: int,
    company_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    conditions: list[ColumnElement[bool]] = []
    if (
        condition := _search(q, Person.display_name, Person.email, Person.department)
    ) is not None:
        conditions.append(condition)
    if active is not None:
        conditions.append(col(Person.active).is_(active))
    if company_id is not None:
        conditions.append(col(Person.company_id) == company_id)
    total = (
        await session.exec(select(func.count()).select_from(Person).where(*conditions))
    ).one()
    rows = (
        await session.exec(
            select(Person)
            .where(*conditions)
            .order_by(func.lower(Person.display_name))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": rows, "count": total}


def _check_link(
    current: uuid.UUID | None, wanted: uuid.UUID | None, may_link: bool
) -> None:
    """Linking a person to an app user needs assets:manage (`may_link`)."""
    if current != wanted and not may_link:
        raise DomainError(
            status_code=403,
            detail="Linking people to app users needs the permission assets:manage",
        )


async def _person_values(
    session: AsyncSession, person_id: uuid.UUID | None, body: PersonFields
) -> dict[str, Any]:
    await _require(session, User, body.user_id, "User")
    await _require(session, Company, body.company_id, "Company")
    if body.user_id:
        linked = (
            await session.exec(
                select(Person.id).where(
                    Person.user_id == body.user_id, Person.id != person_id
                )
            )
        ).first()
        if linked:
            raise DomainError(
                status_code=409, detail="This user is already linked to a person"
            )
    values = body.model_dump()
    values["extra_fields"] = await _extra(session, "person", body.extra_fields)
    return values


async def create_person(
    session: AsyncSession, body: PersonFields, may_link: bool
) -> Person:
    _check_link(None, body.user_id, may_link)
    person = Person(**await _person_values(session, None, body))
    session.add(person)
    await commit(session)
    await session.refresh(person)
    return person


async def update_person(
    session: AsyncSession, person_id: uuid.UUID, body: PersonFields, may_link: bool
) -> Person:
    person = await _get(session, Person, person_id, "Person")
    _check_link(person.user_id, body.user_id, may_link)
    _apply(person, await _person_values(session, person_id, body))
    await commit(session)
    await session.refresh(person)
    return person


async def delete_person(
    session: AsyncSession, person_id: uuid.UUID, actor: User
) -> None:
    person = await _get(session, Person, person_id, "Person")
    _in_use(
        "Person",
        await _count(session, Asset.person_id, person_id),
        "assets",
    )
    await session.delete(person)
    await write_audit_log(
        session, actor.email, "assets.person.delete", message=person.display_name
    )
    await commit(session)


async def list_user_candidates(
    session: AsyncSession, q: str | None, limit: int
) -> dict[str, Any]:
    """App users for linking to people, with the person each is linked to."""
    # API-key service accounts are not people.
    conditions: list[ColumnElement[bool]] = [col(User.is_service_account).is_(False)]
    if (condition := _search(q, User.email, User.full_name)) is not None:
        conditions.append(condition)
    rows = (
        await session.exec(
            select(User, Person.id)
            .outerjoin(Person, col(Person.user_id) == User.id)
            .where(*conditions)
            .order_by(func.lower(func.coalesce(User.full_name, User.email)))
            .limit(limit)
        )
    ).all()
    return {
        "data": [
            {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "active": user.is_active,
                "person_id": person_id,
            }
            for user, person_id in rows
        ]
    }


# Asset types


async def list_types(session: AsyncSession) -> dict[str, Any]:
    counts = (
        select(Asset.type_id, func.count().label("assets"))
        .group_by(col(Asset.type_id))
        .subquery()
    )
    rows = (
        await session.exec(
            select(AssetType, func.coalesce(counts.c.assets, 0))
            .outerjoin(counts, counts.c.type_id == AssetType.id)
            .order_by(func.lower(AssetType.name))
        )
    ).all()
    data = [{**row.model_dump(), "asset_count": assets} for row, assets in rows]
    return {"data": data, "count": len(data)}


async def _type_values(
    session: AsyncSession, type_id: uuid.UUID | None, body: AssetTypeFields
) -> dict[str, Any]:
    duplicate = (
        await session.exec(
            select(AssetType.id).where(
                AssetType.key == body.key, AssetType.id != type_id
            )
        )
    ).first()
    if duplicate:
        raise DomainError(status_code=409, detail="Asset type key already exists")
    values = body.model_dump()
    values["field_definitions"] = check_definitions(body.field_definitions)
    return values


async def create_type(
    session: AsyncSession, body: AssetTypeFields, actor: User
) -> AssetType:
    item = AssetType(**await _type_values(session, None, body))
    session.add(item)
    await write_audit_log(session, actor.email, "assets.type.create", message=item.key)
    await commit(session)
    await session.refresh(item)
    return item


async def update_type(
    session: AsyncSession, type_id: uuid.UUID, body: AssetTypeFields, actor: User
) -> AssetType:
    item = await _get(session, AssetType, type_id, "Asset type")
    # Existing values of removed fields stay stored until the asset is saved.
    _apply(item, await _type_values(session, type_id, body))
    await write_audit_log(session, actor.email, "assets.type.update", message=item.key)
    await commit(session)
    await session.refresh(item)
    return item


async def delete_type(session: AsyncSession, type_id: uuid.UUID, actor: User) -> None:
    item = await _get(session, AssetType, type_id, "Asset type")
    _in_use(
        "Asset type",
        await _count(session, Asset.type_id, type_id),
        "assets",
    )
    _in_use(
        "Asset type",
        await _count(session, AssetModel.type_id, type_id),
        "models",
    )
    await session.delete(item)
    await write_audit_log(session, actor.email, "assets.type.delete", message=item.key)
    await commit(session)


# Asset models


def _model_statement() -> Select[*tuple[Any, ...]]:
    columns: list[Any] = [AssetModel, Company.name]
    return Select[*tuple[Any, ...]](*columns).outerjoin(
        Company, col(Company.id) == AssetModel.manufacturer_id
    )


def _model_public(row: Any) -> dict[str, Any]:
    model, manufacturer = row
    return {**model.model_dump(), "manufacturer_name": manufacturer}


async def list_models(
    session: AsyncSession,
    type_id: uuid.UUID | None,
    q: str | None,
    skip: int,
    limit: int,
) -> dict[str, Any]:
    conditions: list[ColumnElement[bool]] = []
    if type_id:
        conditions.append(col(AssetModel.type_id) == type_id)
    if (
        condition := _search(q, AssetModel.name, AssetModel.part_number, Company.name)
    ) is not None:
        conditions.append(condition)
    statement = _model_statement().where(*conditions)
    total = (
        await session.exec(select(func.count()).select_from(statement.subquery()))
    ).one()
    rows = (
        await session.exec(
            statement.order_by(
                func.lower(func.coalesce(Company.name, "")),
                func.lower(AssetModel.name),
            )
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": [_model_public(row) for row in rows], "count": total}


async def _get_model_public(
    session: AsyncSession, model_id: uuid.UUID
) -> dict[str, Any]:
    row = (
        await session.exec(_model_statement().where(col(AssetModel.id) == model_id))
    ).first()
    if row is None:
        raise DomainError(status_code=404, detail="Model not found")
    return _model_public(row)


async def _model_values(
    session: AsyncSession, body: AssetModelFields
) -> dict[str, Any]:
    asset_type = await session.get(AssetType, body.type_id)
    if asset_type is None:
        raise DomainError(status_code=422, detail="Asset type does not exist")
    await _require(session, Company, body.manufacturer_id, "Manufacturer")
    values = body.model_dump()
    # Defaults may leave required fields empty; the asset form fills them.
    values["default_extra_fields"] = validate_values(
        # Partial on purpose: no required check, no field defaults mixed in.
        [
            {**item, "required": False, "default": None}
            for item in asset_type.field_definitions
        ],
        body.default_extra_fields,
    )
    return values


async def create_model(session: AsyncSession, body: AssetModelFields) -> dict[str, Any]:
    model = AssetModel(**await _model_values(session, body))
    session.add(model)
    await commit(session)
    return await _get_model_public(session, model.id)


async def update_model(
    session: AsyncSession, model_id: uuid.UUID, body: AssetModelFields
) -> dict[str, Any]:
    model = await _get(session, AssetModel, model_id, "Model")
    if model.type_id != body.type_id:
        _in_use(
            "Model",
            await _count(session, Asset.model_id, model_id),
            "assets (type cannot change)",
        )
    _apply(model, await _model_values(session, body))
    await commit(session)
    return await _get_model_public(session, model_id)


async def delete_model(session: AsyncSession, model_id: uuid.UUID, actor: User) -> None:
    model = await _get(session, AssetModel, model_id, "Model")
    _in_use(
        "Model",
        await _count(session, Asset.model_id, model_id),
        "assets",
    )
    orphans = await attachments.collect_orphans(session, "model", model_id)
    await session.delete(model)
    await write_audit_log(
        session, actor.email, "assets.model.delete", message=model.name
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


# Assets

_Parent = aliased(Asset)
_Manufacturer = aliased(Company)
SORTS: dict[str, Any] = {
    "name": func.lower(Asset.name),
    "status": Asset.status,
    "updated_at": Asset.updated_at,
    "warranty_end_date": Asset.warranty_end_date,
}


def _first_image(column: Any, target: Any) -> Any:
    """Id of the primary (else first) image of an asset or model."""
    return (
        select(AssetImage.id)
        .where(column == target)
        .order_by(
            col(AssetImage.is_primary).desc(),
            col(AssetImage.sort_order),
            col(AssetImage.created_at),
        )
        .limit(1)
        .scalar_subquery()
    )


def _asset_statement() -> Select[*tuple[Any, ...]]:
    # Wider than sqlmodel's typed `select` overloads, so the class directly.
    columns: list[Any] = [
        Asset,
        AssetType.name,
        AssetType.icon,
        AssetModel.name,
        _Manufacturer.name,
        Location.name,
        Person.display_name,
        _Parent.name,
        # Thumbnail for lists: own image, else the model's.
        func.coalesce(
            _first_image(col(AssetImage.asset_id), Asset.id),
            _first_image(col(AssetImage.model_id), Asset.model_id),
        ),
    ]
    return (
        Select[*tuple[Any, ...]](*columns)
        .join(AssetType, col(AssetType.id) == Asset.type_id)
        .outerjoin(AssetModel, col(AssetModel.id) == Asset.model_id)
        .outerjoin(
            _Manufacturer,
            col(_Manufacturer.id)
            == func.coalesce(Asset.manufacturer_id, AssetModel.manufacturer_id),
        )
        .outerjoin(Location, col(Location.id) == Asset.location_id)
        .outerjoin(Person, col(Person.id) == Asset.person_id)
        .outerjoin(_Parent, col(_Parent.id) == Asset.parent_id)
    )


def _asset_public(row: Any) -> dict[str, Any]:
    (
        asset,
        type_name,
        type_icon,
        model,
        manufacturer,
        location,
        person,
        parent,
        image_id,
    ) = row
    return {
        **asset.model_dump(),
        "purchase_price": (
            float(asset.purchase_price) if asset.purchase_price is not None else None
        ),
        "type_name": type_name,
        "type_icon": type_icon,
        "model_name": model,
        "manufacturer_name": manufacturer,
        "location_name": location,
        "person_name": person,
        "parent_name": parent,
        "image_id": image_id,
    }


async def list_assets(
    session: AsyncSession,
    *,
    q: str | None = None,
    type_id: uuid.UUID | None = None,
    status: AssetStatus | None = None,
    location_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    manufacturer_id: uuid.UUID | None = None,
    sort: AssetSort = "name",
    skip: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    conditions: list[ColumnElement[bool]] = []
    if (
        condition := _search(
            q, Asset.name, Asset.asset_tag, Asset.serial_number, Asset.hostname
        )
    ) is not None:
        conditions.append(condition)
    for column, value in (
        (Asset.type_id, type_id),
        (Asset.status, status),
        (Asset.location_id, location_id),
        (Asset.person_id, person_id),
        (Asset.parent_id, parent_id),
    ):
        if value is not None:
            conditions.append(col(column) == value)
    if manufacturer_id is not None:
        conditions.append(col(_Manufacturer.id) == manufacturer_id)
    total = (
        await session.exec(
            select(func.count()).select_from(
                _asset_statement().where(*conditions).subquery()
            )
        )
    ).one()
    order = SORTS[sort.lstrip("-")]
    rows = (
        await session.exec(
            _asset_statement()
            .where(*conditions)
            .order_by(order.desc() if sort.startswith("-") else order, col(Asset.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": [_asset_public(row) for row in rows], "count": total}


MAX_TREE = 5000


async def asset_tree(session: AsyncSession) -> dict[str, Any]:
    """Minimal rows of all assets for location/installation graphs."""
    columns: list[Any] = [
        Asset.id,
        Asset.name,
        Asset.status,
        AssetType.name,
        Asset.location_id,
        Asset.parent_id,
    ]
    rows = (
        await session.exec(
            Select[*tuple[Any, ...]](*columns)
            .join(AssetType, col(AssetType.id) == Asset.type_id)
            .order_by(func.lower(Asset.name), col(Asset.id))
            .limit(MAX_TREE + 1)
        )
    ).all()
    return {
        "data": [
            {
                "id": row[0],
                "name": row[1],
                "status": row[2],
                "type_name": row[3],
                "location_id": row[4],
                "parent_id": row[5],
            }
            for row in rows[:MAX_TREE]
        ],
        "truncated": len(rows) > MAX_TREE,
    }


async def get_asset(session: AsyncSession, asset_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.exec(_asset_statement().where(col(Asset.id) == asset_id))
    ).first()
    if row is None:
        raise DomainError(status_code=404, detail="Asset not found")
    return _asset_public(row)


async def _check_asset_parent(
    session: AsyncSession, asset_id: uuid.UUID | None, parent_id: uuid.UUID | None
) -> None:
    current = parent_id
    for _ in range(MAX_DEPTH):
        if current is None:
            return
        if current == asset_id:
            raise DomainError(status_code=422, detail="An asset cannot contain itself")
        parent = await session.get(Asset, current)
        if parent is None:
            raise DomainError(status_code=422, detail="Parent asset does not exist")
        current = parent.parent_id
    raise DomainError(status_code=422, detail="Asset nesting is too deep")


async def _asset_values(
    session: AsyncSession, asset_id: uuid.UUID | None, body: AssetCreate | AssetUpdate
) -> dict[str, Any]:
    asset_type = await session.get(AssetType, body.type_id)
    if asset_type is None:
        raise DomainError(status_code=422, detail="Asset type does not exist")
    model = None
    if body.model_id:
        model = await session.get(AssetModel, body.model_id)
        if model is None:
            raise DomainError(status_code=422, detail="Model does not exist")
        if model.type_id != body.type_id:
            raise DomainError(
                status_code=422, detail="Model belongs to another asset type"
            )
    await _require(session, Location, body.location_id, "Location")
    await _require(session, Person, body.person_id, "Person")
    await _require(session, Company, body.supplier_id, "Supplier")
    await _require(session, Company, body.manufacturer_id, "Manufacturer")
    await _check_asset_parent(session, asset_id, body.parent_id)
    if body.asset_tag:
        duplicate = (
            await session.exec(
                select(Asset.id).where(
                    Asset.asset_tag == body.asset_tag, Asset.id != asset_id
                )
            )
        ).first()
        if duplicate:
            raise DomainError(status_code=409, detail="Asset tag already in use")
    values = body.model_dump(exclude={"status"})
    # Empty fields: model default first, then the field's own default.
    values["extra_fields"] = validate_values(
        asset_type.field_definitions,
        body.extra_fields,
        model.default_extra_fields if model else None,
    )
    return values


def _status_dates(asset: Asset, status: AssetStatus) -> None:
    today = get_datetime_utc().date()
    if status == AssetStatus.IN_USE and asset.in_service_date is None:
        asset.in_service_date = today
    if status == AssetStatus.RETIRED and asset.retired_date is None:
        asset.retired_date = today


def _event(
    asset_id: uuid.UUID,
    kind: str,
    actor: User | None,
    *,
    changes: dict[str, Any] | None = None,
    note: str | None = None,
    source: str = "user",
) -> AssetEvent:
    return AssetEvent(
        asset_id=asset_id,
        kind=kind,
        changes=changes or {},
        note=note,
        source=source,
        actor_id=actor.id if actor else None,
    )


async def create_asset(
    session: AsyncSession, body: AssetCreate, actor: User | None, source: str = "user"
) -> dict[str, Any]:
    asset = Asset(**await _asset_values(session, None, body), status=body.status)
    _status_dates(asset, body.status)
    session.add(asset)
    await session.flush()
    session.add(
        _event(
            asset.id,
            "created",
            actor,
            changes={"status": [None, asset.status]},
            source=source,
        )
    )
    await commit(session)
    return await get_asset(session, asset.id)


async def update_asset(
    session: AsyncSession,
    asset_id: uuid.UUID,
    body: AssetUpdate,
    actor: User | None,
    source: str = "user",
) -> dict[str, Any]:
    asset = await _get(session, Asset, asset_id, "Asset")
    changes = _apply(asset, await _asset_values(session, asset_id, body))
    if "warranty_end_date" in changes:
        asset.warranty_notified_date = None
    if changes:
        session.add(_event(asset_id, "updated", actor, changes=changes, source=source))
    await commit(session)
    return await get_asset(session, asset_id)


async def change_status(
    session: AsyncSession, asset_id: uuid.UUID, body: StatusChange, actor: User
) -> dict[str, Any]:
    asset = await _get(session, Asset, asset_id, "Asset")
    current = AssetStatus(asset.status)
    if body.status == current:
        raise DomainError(status_code=409, detail=f"Asset is already {current}")
    if not allowed(current, body.status):
        raise DomainError(
            status_code=409,
            detail=f"Status cannot change from {current} to {body.status}",
        )
    asset.status = body.status
    asset.updated_at = get_datetime_utc()
    _status_dates(asset, body.status)
    session.add(
        _event(
            asset_id,
            "status",
            actor,
            changes={"status": [current.value, body.status.value]},
            note=body.note,
        )
    )
    await commit(session)
    return await get_asset(session, asset_id)


async def add_note(
    session: AsyncSession, asset_id: uuid.UUID, note: str, actor: User
) -> AssetEvent:
    await _get(session, Asset, asset_id, "Asset")
    event = _event(asset_id, "note", actor, note=note)
    session.add(event)
    await commit(session)
    await session.refresh(event)
    return event


async def delete_asset(session: AsyncSession, asset_id: uuid.UUID, actor: User) -> None:
    asset = await _get(session, Asset, asset_id, "Asset")
    orphans = await attachments.collect_orphans(session, "asset", asset_id)
    await session.delete(asset)
    await write_audit_log(
        session,
        actor.email,
        "assets.asset.delete",
        message=f"{asset.name} ({asset.asset_tag or asset.id})",
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


async def list_events(
    session: AsyncSession, asset_id: uuid.UUID, skip: int, limit: int
) -> dict[str, Any]:
    await _get(session, Asset, asset_id, "Asset")
    condition = col(AssetEvent.asset_id) == asset_id
    total = (
        await session.exec(
            select(func.count()).select_from(AssetEvent).where(condition)
        )
    ).one()
    rows = (
        await session.exec(
            select(AssetEvent, func.coalesce(User.full_name, User.email))
            .outerjoin(User, col(User.id) == AssetEvent.actor_id)
            .where(condition)
            .order_by(col(AssetEvent.occurred_at).desc(), col(AssetEvent.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {
        "data": [{**event.model_dump(), "actor_name": name} for event, name in rows],
        "count": total,
    }

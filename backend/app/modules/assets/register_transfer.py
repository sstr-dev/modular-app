"""Import and export of services (with relations) and consumables (with
stock), built on the structured import helpers (`structured.py`).

Services (YAML/JSON) are matched by key and environment; fields left out keep
their stored values. Relations from a service are listed per kind and point
to other services (by key) or assets (`{asset: name, tag or hostname}`); they
are added, never removed, and checked for duplicates and cycles like in the
UI. Consumables (CSV, .xlsx, YAML, JSON) are matched by part number, else by
name; `Stock: <location path>` columns set the counted stock through an
inventory booking, so the movement history stays complete.
"""

import asyncio
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import Response
from pydantic import ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import or_
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.core.schemas import Schema
from app.modules.assets import cmdb, service
from app.modules.assets.fields import FieldDefinition, grouped, validate_values
from app.modules.assets.models import (
    Asset,
    CiRelation,
    Company,
    ConsumableItem,
    ConsumableMovement,
    ConsumableStock,
    Person,
    Service,
    SoftwareProduct,
)
from app.modules.assets.schemas import (
    ConsumableFields,
    Criticality,
    Deployment,
    Environment,
    ExportFormat,
    ServiceFields,
    ServiceKind,
    ServiceStatus,
)
from app.modules.assets.structured import (
    DocumentFormat,
    MasterFormat,
    Report,
    _company,
    _document_response,
    _entries,
    _finish,
    _rows,
    _validation_message,
    location_path,
    parse_document,
    split_path,
)
from app.modules.assets.transfer import (
    RowError,
    _extra,
    _format_response,
    _location_paths,
    _normal,
    _number,
)
from app.modules.users.models import User

RELATION_KINDS = tuple(cmdb.KINDS)


class RelationRef(Schema):
    model_config = ConfigDict(extra="forbid")
    service: str | None = Field(default=None, max_length=64)
    environment: Environment | None = None
    asset: str | None = Field(default=None, max_length=255)
    required: bool | None = None
    note: str | None = Field(default=None, max_length=255)


class ServiceEntry(Schema):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$", max_length=64)
    name: str = Field(min_length=1, max_length=255)
    kind: ServiceKind = "application"
    environment: Environment = "prod"
    status: ServiceStatus = "active"
    criticality: Criticality = "medium"
    description: str | None = Field(default=None, max_length=10000)
    owner: str | None = Field(default=None, description="Person: email or name.")
    product: str | None = Field(default=None, description="Software product name.")
    version: str | None = Field(default=None, max_length=64)
    deployment: Deployment | None = None
    container_image: str | None = Field(default=None, max_length=255)
    container_name: str | None = Field(default=None, max_length=128)
    url: str | None = Field(default=None, max_length=512)
    documentation_url: str | None = Field(default=None, max_length=512)
    catalog_visible: bool = False
    catalog_category: str | None = Field(default=None, max_length=64)
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    runs_on: list[RelationRef] = Field(default_factory=list)
    depends_on: list[RelationRef] = Field(default_factory=list)
    connected_to: list[RelationRef] = Field(default_factory=list)
    routes_through: list[RelationRef] = Field(default_factory=list)
    powered_by: list[RelationRef] = Field(default_factory=list)
    backed_up_by: list[RelationRef] = Field(default_factory=list)
    part_of: list[RelationRef] = Field(default_factory=list)
    member_of: list[RelationRef] = Field(default_factory=list)

    @field_validator(*RELATION_KINDS, mode="before")
    @classmethod
    def as_list(cls, value: Any) -> Any:
        """`depends_on: redis`, `[redis, db]` or `{asset: Unraid}`."""
        items = value if isinstance(value, list) else [value]
        return [{"service": item} if isinstance(item, str) else item for item in items]


# Services


async def _person(session: AsyncSession, text: str) -> uuid.UUID:
    rows = (
        await session.exec(
            select(Person.id).where(
                or_(
                    func.lower(func.coalesce(Person.email, "")) == text.lower(),
                    func.lower(Person.display_name) == text.lower(),
                )
            )
        )
    ).all()
    if len(rows) != 1:
        raise RowError(
            f"Owner {text!r}: {'no person' if not rows else 'several people'} found"
        )
    return rows[0]


async def _product(session: AsyncSession, text: str) -> uuid.UUID:
    rows = (
        await session.exec(
            select(SoftwareProduct.id).where(
                func.lower(SoftwareProduct.name) == text.lower()
            )
        )
    ).all()
    if len(rows) != 1:
        raise RowError(f"Product {text!r}: {'not found' if not rows else 'ambiguous'}")
    return rows[0]


async def _asset(session: AsyncSession, text: str) -> uuid.UUID:
    """Asset by tag, then hostname, then name (each must be unique)."""
    for condition in (
        col(Asset.asset_tag) == text,
        func.lower(func.coalesce(Asset.hostname, "")) == text.lower(),
        func.lower(Asset.name) == text.lower(),
    ):
        rows = (await session.exec(select(Asset.id).where(condition))).all()
        if len(rows) == 1:
            return rows[0]
        if len(rows) > 1:
            raise RowError(f"Asset {text!r} is ambiguous; use its asset tag")
    raise RowError(f"Asset {text!r} not found")


async def _upsert_service(
    session: AsyncSession, entry: ServiceEntry, report: Report
) -> Service:
    existing = (
        await session.exec(
            select(Service).where(
                Service.key == entry.key, Service.environment == entry.environment
            )
        )
    ).first()
    given = entry.model_fields_set
    current = existing.model_dump() if existing else {}
    values: dict[str, Any] = {
        name: getattr(entry, name) if name in given or not existing else current[name]
        for name in ServiceFields.model_fields
        if name not in ("owner_person_id", "software_product_id", "extra_fields")
    }
    values["owner_person_id"] = (
        await _person(session, entry.owner)
        if entry.owner
        else current.get("owner_person_id")
    )
    values["software_product_id"] = (
        await _product(session, entry.product)
        if entry.product
        else current.get("software_product_id")
    )
    values["extra_fields"] = {**current.get("extra_fields", {}), **entry.extra_fields}
    body = ServiceFields.model_validate(values)
    stored = body.model_dump()
    stored["extra_fields"] = validate_values(
        await service.field_definitions(session, "service"), body.extra_fields
    )
    label = f"{entry.key} ({entry.environment})"
    if existing is None:
        item = Service(**stored)
        session.add(item)
        await session.flush()
        report.add("service", label, "created")
        return item
    changed = service._apply(existing, stored)
    report.add("service", label, "updated" if changed else "unchanged")
    return existing


async def _relate(
    session: AsyncSession,
    source: Service,
    kind: str,
    ref: RelationRef,
    report: Report,
) -> None:
    if (ref.asset is None) == (ref.service is None):
        raise RowError("Give a service key or {asset: …}")
    if ref.asset:
        target = await _asset(session, ref.asset)
        asset_id, service_id = target, None
        name = ref.asset
    else:
        environment = ref.environment or source.environment
        found = (
            await session.exec(
                select(Service.id).where(
                    Service.key == ref.service, Service.environment == environment
                )
            )
        ).first()
        if found is None:
            raise RowError(f"Service {ref.service!r} ({environment}) not found")
        target = found
        asset_id, service_id = None, target
        name = str(ref.service)
    label = f"{source.key} {cmdb.KINDS[kind].label} {name}"
    try:
        await cmdb.check_duplicate(session, kind, source.id, target)
    except DomainError:
        report.add("relation", label, "unchanged")
        return
    await cmdb.check_cycle(session, kind, source.id, target)
    session.add(
        CiRelation(
            kind=kind,
            source_service_id=source.id,
            required=cmdb.KINDS[kind].required
            if ref.required is None
            else ref.required,
            note=ref.note,
            source="import",
            target_asset_id=asset_id,
            target_service_id=service_id,
        )
    )
    await session.flush()
    report.add("relation", label, "created")


async def import_services(
    session: AsyncSession, text: str, fmt: DocumentFormat, dry_run: bool, actor: User
) -> dict[str, Any]:
    """Create or update services, then add their relations (two passes, so
    services may refer to ones further down in the file)."""
    report = Report()
    entries: list[tuple[ServiceEntry, Service]] = []
    for index, raw in enumerate(_entries(parse_document(text, fmt), "services"), 1):
        label = (
            str(raw.get("key")) if isinstance(raw, dict) and raw.get("key") else ""
        ) or f"Entry {index}"
        try:
            entry = ServiceEntry.model_validate(raw)
            entries.append((entry, await _upsert_service(session, entry, report)))
        except ValidationError as error:
            report.error(label, _validation_message(error))
        except RowError as error:
            report.error(label, str(error))
        except DomainError as error:
            report.error(label, str(error.detail))
    for entry, item in entries:
        for kind in RELATION_KINDS:
            for ref in getattr(entry, kind):
                try:
                    await _relate(session, item, kind, ref, report)
                except RowError as error:
                    report.error(f"{entry.key} {kind}", str(error))
                except DomainError as error:
                    report.error(f"{entry.key} {kind}", str(error.detail))
    return await _finish(
        session, report, dry_run, actor, "assets.services.import", "Services"
    )


async def export_services(session: AsyncSession, fmt: DocumentFormat) -> Response:
    """Services with their outgoing relations, importable again. Relations
    that start at an asset are not included."""
    people = {
        person_id: email or name
        for person_id, email, name in (
            await session.exec(select(Person.id, Person.email, Person.display_name))
        ).all()
    }
    products = dict(
        (await session.exec(select(SoftwareProduct.id, SoftwareProduct.name))).all()
    )
    services = list(
        (
            await session.exec(
                select(Service).order_by(Service.key, Service.environment)
            )
        ).all()
    )
    by_id = {item.id: item for item in services}
    assets = {
        asset_id: tag or name
        for asset_id, tag, name in (
            await session.exec(select(Asset.id, Asset.asset_tag, Asset.name))
        ).all()
    }
    relations: dict[uuid.UUID, list[CiRelation]] = {}
    for relation in (
        await session.exec(
            select(CiRelation).where(col(CiRelation.source_service_id).is_not(None))
        )
    ).all():
        assert relation.source_service_id
        relations.setdefault(relation.source_service_id, []).append(relation)
    defaults = {
        name: field.default for name, field in ServiceEntry.model_fields.items()
    }
    document = []
    for item in services:
        entry: dict[str, Any] = {"key": item.key, "name": item.name}
        for name in ServiceFields.model_fields:
            if name in ("key", "name", "owner_person_id", "software_product_id"):
                continue
            value = getattr(item, name)
            if value != defaults.get(name) and value not in (None, {}, []):
                entry[name] = value
        if item.owner_person_id in people:
            entry["owner"] = people[item.owner_person_id]
        if item.software_product_id in products:
            entry["product"] = products[item.software_product_id]
        for relation in relations.get(item.id, []):
            ref: dict[str, Any] | str
            if relation.target_service_id in by_id:
                target = by_id[relation.target_service_id]
                ref = (
                    target.key
                    if target.environment == item.environment
                    else {"service": target.key, "environment": target.environment}
                )
            elif relation.target_asset_id in assets:
                ref = {"asset": assets[relation.target_asset_id]}
            else:
                continue
            extra: dict[str, Any] = {}
            if relation.required != cmdb.KINDS[relation.kind].required:
                extra["required"] = relation.required
            if relation.note:
                extra["note"] = relation.note
            if extra:
                ref = {**({"service": ref} if isinstance(ref, str) else ref), **extra}
            entry.setdefault(relation.kind, []).append(ref)
        document.append(entry)
    return _document_response({"services": document}, fmt, "services")


# Consumables

CONSUMABLE_COLUMNS = {
    "name": "name", "category": "category", "unit": "unit",
    "minimumstock": "min_stock", "minstock": "min_stock",
    "partnumber": "part_number", "manufacturer": "manufacturer",
    "supplier": "supplier", "unitprice": "unit_price", "price": "unit_price",
    "currency": "currency", "notes": "notes",
}  # fmt: skip
STOCK_PREFIX = "stock"


def _decimal(text: str, label: str) -> Decimal:
    try:
        return _number(text)
    except RowError, InvalidOperation, ValueError:
        raise RowError(f"{label}: {text!r} is not a number") from None


async def _consumable_row(
    session: AsyncSession,
    row: dict[str, str],
    custom: dict[str, FieldDefinition],
    actor: User,
    report: Report,
) -> None:
    values: dict[str, str] = {}
    extra: dict[str, Any] = {}
    stock: dict[str, int] = {}
    for column, text in row.items():
        if not text:
            continue
        normal = _normal(column)
        if normal in CONSUMABLE_COLUMNS:
            values[CONSUMABLE_COLUMNS[normal]] = text
        elif normal.startswith(STOCK_PREFIX) and ":" in column:
            amount = _decimal(text, column)
            if amount < 0 or amount != amount.to_integral():
                raise RowError(f"{column}: whole number of at least 0 expected")
            stock[column.split(":", 1)[1].strip()] = int(amount)
        elif normal in custom:
            extra[custom[normal].key] = _extra(custom[normal], text)
    name = values.get("name")
    if not name:
        raise RowError("Name is required")
    condition = (
        func.lower(func.coalesce(ConsumableItem.part_number, ""))
        == values["part_number"].lower()
        if values.get("part_number")
        else func.lower(ConsumableItem.name) == name.lower()
    )
    matches = (await session.exec(select(ConsumableItem).where(condition))).all()
    if len(matches) > 1:
        raise RowError("Several consumables match; add the part number")
    found = matches[0] if matches else None
    current = found.model_dump() if found else {}
    data: dict[str, Any] = {
        "name": name,
        "category": values.get("category", current.get("category")),
        "unit": values.get("unit", current.get("unit", "pcs")),
        "part_number": values.get("part_number", current.get("part_number")),
        "min_stock": int(_decimal(values["min_stock"], "Minimum stock"))
        if "min_stock" in values
        else current.get("min_stock"),
        "unit_price": _decimal(values["unit_price"], "Unit price")
        if "unit_price" in values
        else current.get("unit_price"),
        "currency": values["currency"].upper()
        if "currency" in values
        else current.get("currency"),
        "notes": values.get("notes", current.get("notes")),
        "manufacturer_id": await _company(
            session, values["manufacturer"], report, "manufacturer"
        )
        if "manufacturer" in values
        else current.get("manufacturer_id"),
        "supplier_id": await _company(session, values["supplier"], report, "supplier")
        if "supplier" in values
        else current.get("supplier_id"),
    }
    body = ConsumableFields.model_validate(
        {
            **data,
            "compatible_model_ids": current.get("compatible_model_ids", []),
            "extra_fields": {**current.get("extra_fields", {}), **extra},
        }
    )
    stored = body.model_dump()
    stored["compatible_model_ids"] = [str(item) for item in body.compatible_model_ids]
    stored["extra_fields"] = validate_values(
        await service.field_definitions(session, "consumable_item"), body.extra_fields
    )
    if found is None:
        found = ConsumableItem(**stored)
        session.add(found)
        await session.flush()
        action = "created"
    else:
        action = "updated" if service._apply(found, stored) else "unchanged"
    for path, quantity in stock.items():
        parts = split_path(path)
        if not parts:
            raise RowError("Stock column without location")
        location_id = await location_path(session, parts, report)
        assert location_id
        row_stock = (
            await session.exec(
                select(ConsumableStock).where(
                    col(ConsumableStock.item_id) == found.id,
                    col(ConsumableStock.location_id) == location_id,
                )
            )
        ).first()
        if row_stock is None:
            row_stock = ConsumableStock(
                item_id=found.id, location_id=location_id, quantity=0
            )
            session.add(row_stock)
        delta = quantity - row_stock.quantity
        if delta:
            row_stock.quantity = quantity
            session.add(
                ConsumableMovement(
                    item_id=found.id, kind="adjust", location_id=location_id,
                    quantity_delta=delta, actor_id=actor.id, note="Import",
                )
            )  # fmt: skip
            if action == "unchanged":
                action = "updated"
    await session.flush()
    report.add("consumable", name, action)


async def import_consumables(
    session: AsyncSession,
    *,
    content: bytes | None,
    filename: str | None,
    text: str | None,
    fmt: MasterFormat,
    dry_run: bool,
    actor: User,
) -> dict[str, Any]:
    """Create or update consumables and set counted stock per location."""
    rows = await _rows(content, filename, text, fmt)
    definitions = [
        FieldDefinition.model_validate(raw)
        for raw in await service.field_definitions(session, "consumable_item")
    ]
    custom = {
        _normal(name): definition
        for definition in definitions
        for name in (definition.key, definition.label)
    }
    report = Report()
    columns = list(dict.fromkeys(column for row in rows for column in row))
    unknown = [
        column
        for column in columns
        if _normal(column) not in CONSUMABLE_COLUMNS
        and _normal(column) not in custom
        and not (_normal(column).startswith(STOCK_PREFIX) and ":" in column)
    ]
    if unknown:
        report.error("Columns", f"Ignored unknown columns: {', '.join(unknown)}")
    for index, row in enumerate(rows, 1):
        name = row.get("Name") or row.get("name") or ""
        label = f"Row {index}" + (f" ({name[:60]})" if name else "")
        try:
            await _consumable_row(session, row, custom, actor, report)
        except RowError as error:
            report.error(label, str(error))
        except DomainError as error:
            report.error(label, str(error.detail))
        except ValidationError as error:
            report.error(label, _validation_message(error))
    return await _finish(
        session, report, dry_run, actor, "assets.consumables.import", "Consumables"
    )


async def export_consumables(session: AsyncSession, fmt: ExportFormat) -> Response:
    """Consumables with one `Stock: <location>` column per stocked location;
    the import reads the same columns."""
    definitions = grouped(
        [
            FieldDefinition.model_validate(raw)
            for raw in await service.field_definitions(session, "consumable_item")
        ]
    )
    companies = dict((await session.exec(select(Company.id, Company.name))).all())
    paths = await _location_paths(session)
    stock: dict[uuid.UUID, dict[uuid.UUID, int]] = {}
    for row in (await session.exec(select(ConsumableStock))).all():
        stock.setdefault(row.item_id, {})[row.location_id] = row.quantity
    used = sorted(
        {location for item in stock.values() for location in item},
        key=lambda location: paths.get(location, "").lower(),
    )
    header = [
        "Name", "Category", "Unit", "Minimum stock", "Part number", "Manufacturer",
        "Supplier", "Unit price", "Currency", "Notes",
        *(definition.label for definition in definitions),
        *(f"Stock: {paths.get(location, location)}" for location in used),
    ]  # fmt: skip
    rows = []
    for item in (
        await session.exec(
            select(ConsumableItem).order_by(func.lower(ConsumableItem.name))
        )
    ).all():
        rows.append([
            item.name, item.category, item.unit, item.min_stock, item.part_number,
            companies.get(item.manufacturer_id) if item.manufacturer_id else None,
            companies.get(item.supplier_id) if item.supplier_id else None,
            item.unit_price, item.currency, item.notes,
            *(item.extra_fields.get(definition.key) for definition in definitions),
            *(stock.get(item.id, {}).get(location) for location in used),
        ])  # fmt: skip
    return await asyncio.to_thread(_format_response, "consumables", fmt, header, rows)

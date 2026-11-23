"""Import and export of asset types with models (YAML/JSON) and import of
locations, companies and people (CSV, .xlsx, YAML or JSON).

Both imports run in one transaction: every item is validated with the same
rules as the forms and written; a dry run rolls the transaction back, so the
report shows exactly what an import would do. Items are matched, never
deleted: types by key, models by type and name, locations by path, companies
by name, people by email or name. Fields of a type that the document does not
mention stay; empty cells keep the stored value.
"""

import asyncio
import json
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Literal, get_args

import yaml
from fastapi import Response
from pydantic import ConfigDict, Field, ValidationError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import tabular
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.schemas import Schema
from app.modules.assets import service
from app.modules.assets.fields import FieldDefinition, check_definitions
from app.modules.assets.models import (
    AssetModel,
    AssetType,
    Company,
    CustomFieldSet,
    Location,
    Person,
)
from app.modules.assets.schemas import (
    AssetModelFields,
    AssetTypeFields,
    CompanyFields,
    FieldSetEntity,
    LocationFields,
    PersonFields,
    TypeCategory,
)
from app.modules.assets.transfer import (
    FALSE,
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    TRUE,
    RowError,
    _choice,
    _extra,
    _normal,
)
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User

DocumentFormat = Literal["yaml", "json"]
MasterFormat = Literal["csv", "xlsx", "yaml", "json"]
MasterEntity = Literal["locations", "companies", "people"]
MAX_TEXT_BYTES = 1024 * 1024
MAX_REPORTED_ITEMS = 1000
MAX_REPORTED_ERRORS = 200


class Report:
    def __init__(self) -> None:
        self.items: list[dict[str, str]] = []
        self.errors: list[dict[str, str]] = []
        self.counts = {"created": 0, "updated": 0, "unchanged": 0}

    def add(self, kind: str, name: str, action: str) -> None:
        self.counts[action] += 1
        if len(self.items) < MAX_REPORTED_ITEMS:
            self.items.append({"kind": kind, "name": name, "action": action})

    def error(self, item: str, message: str) -> None:
        if len(self.errors) < MAX_REPORTED_ERRORS:
            self.errors.append({"item": item, "message": message})
        self.counts.setdefault("errors", 0)
        self.counts["errors"] += 1

    def result(self, dry_run: bool) -> dict[str, Any]:
        return {
            "dry_run": dry_run,
            "created": self.counts["created"],
            "updated": self.counts["updated"],
            "unchanged": self.counts["unchanged"],
            "error_count": self.counts.get("errors", 0),
            "items": self.items,
            "errors": self.errors,
        }


def _validation_message(error: ValidationError) -> str:
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    return f"{where}: {first['msg']}" if where else first["msg"]


async def _finish(
    session: AsyncSession,
    report: Report,
    dry_run: bool,
    actor: User,
    action: str,
    what: str,
) -> dict[str, Any]:
    """Commit, or roll back a dry run (nothing written, report unchanged)."""
    if dry_run:
        await session.rollback()
    else:
        counts = report.counts
        await write_audit_log(
            session,
            actor.email,
            action,
            message=f"{what}: {counts['created']} created, {counts['updated']} "
            f"updated, {counts.get('errors', 0)} errors",
        )
        await commit(session)
    return report.result(dry_run)


def parse_document(text: str, fmt: DocumentFormat) -> Any:
    if len(text.encode()) > MAX_TEXT_BYTES:
        raise DomainError(status_code=413, detail="At most 1 MiB of text")
    try:
        if fmt == "json":
            return json.loads(text)
        return yaml.safe_load(text)
    except json.JSONDecodeError as error:
        raise DomainError(
            status_code=422, detail=f"Invalid JSON (line {error.lineno}): {error.msg}"
        ) from None
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = f" (line {mark.line + 1})" if mark else ""
        problem = getattr(error, "problem", None) or "syntax error"
        raise DomainError(
            status_code=422, detail=f"Invalid YAML{line}: {problem}"
        ) from None


# Types and models


class ModelEntry(Schema):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    manufacturer: str | None = Field(default=None, max_length=128)
    part_number: str | None = Field(default=None, max_length=128)
    defaults: dict[str, Any] = Field(default_factory=dict)


class TypeEntry(Schema):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    name: str = Field(min_length=1, max_length=128)
    category: TypeCategory = "other"
    icon: str | None = Field(default=None, max_length=64)
    inventory_capable: bool = False
    fields: list[FieldDefinition] = Field(default_factory=list)
    models: list[ModelEntry] = Field(default_factory=list)


def _entries(data: Any, key: str) -> list[Any]:
    if isinstance(data, dict) and key in data:
        data = data[key]
    if data is None:
        return []
    if not isinstance(data, list):
        raise DomainError(
            status_code=422, detail=f"Expected a list of {key} (or `{key}:` with one)"
        )
    if len(data) > MAX_IMPORT_ROWS:
        raise DomainError(
            status_code=413, detail=f"At most {MAX_IMPORT_ROWS} entries per import"
        )
    return data


async def _company(
    session: AsyncSession, name: str, report: Report, role: str | None = None
) -> uuid.UUID:
    """Company by name (case-insensitive); created when missing."""
    found = (
        await session.exec(
            select(Company).where(func.lower(Company.name) == name.strip().lower())
        )
    ).first()
    if found:
        return found.id
    company = Company(name=name.strip()[:128], roles=[role] if role else [])
    session.add(company)
    await session.flush()
    report.add("company", company.name, "created")
    return company.id


async def _upsert_type(
    session: AsyncSession, entry: TypeEntry, report: Report
) -> AssetType:
    existing = (
        await session.exec(select(AssetType).where(AssetType.key == entry.key))
    ).first()
    fields: dict[str, FieldDefinition] = {}
    if existing:
        for raw in existing.field_definitions:
            definition = FieldDefinition.model_validate(raw)
            fields[definition.key] = definition
    for definition in entry.fields:
        fields[definition.key] = definition  # replaced or added, never removed
    body = AssetTypeFields(
        key=entry.key,
        name=entry.name,
        category=entry.category,
        icon=entry.icon or (existing.icon if existing else None),
        field_definitions=list(fields.values()),
        inventory_capable=entry.inventory_capable,
    )
    values = await service._type_values(
        session, existing.id if existing else None, body
    )
    if existing is None:
        item = AssetType(**values)
        session.add(item)
        await session.flush()
        report.add("type", entry.key, "created")
        return item
    changed = service._apply(existing, values)
    report.add("type", entry.key, "updated" if changed else "unchanged")
    return existing


async def _upsert_model(
    session: AsyncSession, asset_type: AssetType, entry: ModelEntry, report: Report
) -> None:
    manufacturer = (
        await _company(session, entry.manufacturer, report, "manufacturer")
        if entry.manufacturer
        else None
    )
    existing = (
        await session.exec(
            select(AssetModel).where(
                AssetModel.type_id == asset_type.id,
                func.lower(AssetModel.name) == entry.name.lower(),
            )
        )
    ).first()
    body = AssetModelFields(
        name=entry.name,
        type_id=asset_type.id,
        manufacturer_id=manufacturer
        or (existing.manufacturer_id if existing else None),
        part_number=entry.part_number or (existing.part_number if existing else None),
        default_extra_fields={
            **(existing.default_extra_fields if existing else {}),
            **entry.defaults,
        },
    )
    values = await service._model_values(session, body)
    name = f"{asset_type.key} / {entry.name}"
    if existing is None:
        session.add(AssetModel(**values))
        await session.flush()
        report.add("model", name, "created")
    else:
        changed = service._apply(existing, values)
        report.add("model", name, "updated" if changed else "unchanged")


async def import_definitions(
    session: AsyncSession,
    text: str,
    fmt: DocumentFormat,
    dry_run: bool,
    actor: User,
) -> dict[str, Any]:
    """Create or extend asset types (with fields) and their models, and the
    custom field sets of the other entities (`field_sets:`)."""
    report = Report()
    data = parse_document(text, fmt)
    if isinstance(data, dict):
        if unknown := set(data) - {"types", "field_sets"}:
            raise DomainError(
                status_code=422,
                detail=f"Unknown sections: {', '.join(sorted(map(str, unknown)))}"
                " (expected types, field_sets)",
            )
        await _import_field_sets(session, data.get("field_sets"), report)
        types = _entries(data.get("types"), "types")
    else:
        types = _entries(data, "types")
    for index, raw in enumerate(types, 1):
        label = (
            str(raw.get("key")) if isinstance(raw, dict) and raw.get("key") else ""
        ) or f"Entry {index}"
        try:
            entry = TypeEntry.model_validate(raw)
        except ValidationError as error:
            report.error(label, _validation_message(error))
            continue
        try:
            asset_type = await _upsert_type(session, entry, report)
        except DomainError as error:
            report.error(label, str(error.detail))
            continue
        for model in entry.models:
            try:
                await _upsert_model(session, asset_type, model, report)
            except (DomainError, ValidationError) as error:
                message = (
                    _validation_message(error)
                    if isinstance(error, ValidationError)
                    else str(error.detail)
                )
                report.error(f"{entry.key} / {model.name}", message)
    return await _finish(
        session, report, dry_run, actor, "assets.definitions.import", "Types"
    )


FIELD_SET_ENTITIES: tuple[FieldSetEntity, ...] = get_args(FieldSetEntity)


async def _import_field_sets(session: AsyncSession, raw: Any, report: Report) -> None:
    """Fields per entity: added or replaced by key, never removed."""
    if raw is None:
        return
    if not isinstance(raw, dict):
        raise DomainError(
            status_code=422,
            detail=f"field_sets: expected a mapping of {', '.join(FIELD_SET_ENTITIES)}",
        )
    for entity, fields in raw.items():
        label = f"field_sets.{entity}"
        if entity not in FIELD_SET_ENTITIES:
            report.error(label, f"Unknown entity; use {', '.join(FIELD_SET_ENTITIES)}")
            continue
        try:
            definitions = [
                FieldDefinition.model_validate(item) for item in (fields or [])
            ]
        except ValidationError as error:
            report.error(label, _validation_message(error))
            continue
        row = (
            await session.exec(
                select(CustomFieldSet).where(CustomFieldSet.entity == entity)
            )
        ).first()
        merged = {
            item["key"]: FieldDefinition.model_validate(item)
            for item in (row.field_definitions if row else [])
        }
        merged.update({item.key: item for item in definitions})
        try:
            checked = check_definitions(list(merged.values()))
        except DomainError as error:
            report.error(label, str(error.detail))
            continue
        if row is None:
            session.add(CustomFieldSet(entity=entity, field_definitions=checked))
            report.add("field set", entity, "created")
        elif row.field_definitions != checked:
            row.field_definitions = checked
            row.updated_at = get_datetime_utc()
            report.add("field set", entity, "updated")
        else:
            report.add("field set", entity, "unchanged")
    await session.flush()


def _document_response(document: Any, fmt: DocumentFormat, name: str) -> Response:
    if fmt == "json":
        content = json.dumps(document, indent=2, ensure_ascii=False, default=str)
        media = "application/json"
    else:
        content = yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=100
        )
        media = "application/yaml"
    stamp = date.today().isoformat()
    return Response(
        content=content.encode(),
        media_type=f"{media}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.{fmt}"'},
    )


def _compact(definition: dict[str, Any]) -> dict[str, Any]:
    """Field definition without empty or default keys (readable files)."""
    defaults = {"type": "text", "required": False, "options": [], "unit": None,
                "help": None, "default": None}  # fmt: skip
    return {
        key: value
        for key, value in definition.items()
        if key in ("key", "label") or defaults.get(key, object()) != value
    }


async def export_definitions(session: AsyncSession, fmt: DocumentFormat) -> Response:
    """All asset types with their fields and models and the custom field sets
    of the other entities, importable again."""
    companies = dict((await session.exec(select(Company.id, Company.name))).all())
    models: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for model in (
        await session.exec(select(AssetModel).order_by(func.lower(AssetModel.name)))
    ).all():
        entry: dict[str, Any] = {"name": model.name}
        if model.manufacturer_id:
            entry["manufacturer"] = companies.get(model.manufacturer_id)
        if model.part_number:
            entry["part_number"] = model.part_number
        if model.default_extra_fields:
            entry["defaults"] = model.default_extra_fields
        models.setdefault(model.type_id, []).append(entry)
    types = []
    for item in (await session.exec(select(AssetType).order_by(AssetType.key))).all():
        entry = {"key": item.key, "name": item.name, "category": item.category}
        if item.icon:
            entry["icon"] = item.icon
        if item.inventory_capable:
            entry["inventory_capable"] = True
        if item.field_definitions:
            entry["fields"] = [_compact(raw) for raw in item.field_definitions]
        if item.id in models:
            entry["models"] = models[item.id]
        types.append(entry)
    field_sets = {
        row.entity: [_compact(raw) for raw in row.field_definitions]
        for row in (
            await session.exec(select(CustomFieldSet).order_by(CustomFieldSet.entity))
        ).all()
        if row.field_definitions
    }
    document: dict[str, Any] = {"types": types}
    if field_sets:
        document["field_sets"] = field_sets
    return _document_response(document, fmt, "asset-types")


# Locations, companies, people

COLUMNS: dict[str, dict[str, str]] = {
    "locations": {
        "path": "path", "name": "name", "kind": "kind", "type": "kind",
        "operatedby": "company", "company": "company",
        "description": "description",
    },
    "companies": {
        "name": "name", "roles": "roles", "role": "roles", "website": "website",
        "supportportal": "support_url", "supporturl": "support_url",
        "supportemail": "support_email", "supportphone": "support_phone",
        "customernumber": "customer_number", "active": "active", "notes": "notes",
    },
    "people": {
        "name": "display_name", "displayname": "display_name", "email": "email",
        "phone": "phone", "department": "department", "company": "company",
        "active": "active",
    },
}  # fmt: skip
FIELD_SET = {"locations": "location", "companies": "company", "people": "person"}
LOCATION_KINDS = {
    "site": "Site", "building": "Building", "room": "Room", "rack": "Rack",
    "shelf": "Shelf", "datacenter": "Data center", "other": "Other",
}  # fmt: skip
ROLES = {
    "manufacturer": "Manufacturer",
    "supplier": "Supplier",
    "service_provider": "Service provider",
}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return ", ".join(_text(item) for item in value)
    return str(value).strip()


def _bool(text: str, label: str) -> bool:
    lowered = text.lower()
    if lowered in TRUE:
        return True
    if lowered in FALSE:
        return False
    raise RowError(f"{label}: {text!r} is not yes or no")


async def _rows(
    content: bytes | None, filename: str | None, text: str | None, fmt: MasterFormat
) -> list[dict[str, str]]:
    """Rows as {column: text} from a file or pasted text."""
    if fmt in ("csv", "xlsx"):
        raw = content if content is not None else (text or "").encode()
        if len(raw) > MAX_IMPORT_BYTES:
            raise DomainError(status_code=413, detail="At most 5 MiB per import")
        table = await asyncio.to_thread(
            tabular.read_table,
            raw,
            filename or f"import.{fmt}",
            None,
            MAX_IMPORT_ROWS,
        )
        return [dict(zip(table.header, row, strict=True)) for row in table.rows]
    source = text if text is not None else (content or b"").decode("utf-8-sig")
    document: DocumentFormat = "json" if fmt == "json" else "yaml"
    rows = []
    for index, item in enumerate(
        _entries(parse_document(source, document), "items"), 1
    ):
        if not isinstance(item, dict):
            raise DomainError(status_code=422, detail=f"Entry {index} is not a mapping")
        row: dict[str, str] = {}
        for key, value in item.items():
            if isinstance(value, dict):  # e.g. stock: {Office: 5}
                for sub, inner in value.items():
                    row[f"{key}: {sub}"] = _text(inner)
            else:
                row[str(key)] = _text(value)
        rows.append(row)
    return rows


def split_path(path: str) -> list[str]:
    return [part for part in re.split(r"\s*/\s*", path) if part]


async def _child(
    session: AsyncSession, parent: uuid.UUID | None, name: str
) -> Location | None:
    return (
        await session.exec(
            select(Location).where(
                col(Location.parent_id) == parent
                if parent
                else col(Location.parent_id).is_(None),
                func.lower(Location.name) == name.lower(),
            )
        )
    ).first()


async def location_path(
    session: AsyncSession, parts: list[str], report: Report
) -> uuid.UUID | None:
    """Location of a path like ["Home", "Office"]; missing levels are created."""
    parent: uuid.UUID | None = None
    for depth, part in enumerate(parts):
        found = await _child(session, parent, part)
        if found is None:
            found = Location(name=part[:128], parent_id=parent)
            session.add(found)
            await session.flush()
            report.add("location", " / ".join(parts[: depth + 1]), "created")
        parent = found.id
    return parent


class _Master:
    def __init__(
        self,
        session: AsyncSession,
        entity: MasterEntity,
        definitions: list[FieldDefinition],
        report: Report,
    ) -> None:
        self.session, self.entity, self.report = session, entity, report
        self.custom = {
            _normal(name): definition
            for definition in definitions
            for name in (definition.key, definition.label)
        }

    def split(self, row: dict[str, str]) -> tuple[dict[str, str], dict[str, Any]]:
        """Known columns and parsed custom fields; empty cells are skipped."""
        values: dict[str, str] = {}
        extra: dict[str, Any] = {}
        for column, value in row.items():
            if not value:
                continue
            name = _normal(column)
            if name in COLUMNS[self.entity]:
                values[COLUMNS[self.entity][name]] = value
            elif name in self.custom:
                definition = self.custom[name]
                extra[definition.key] = _extra(definition, value)
        return values, extra

    def unknown(self, columns: list[str]) -> list[str]:
        known = set(COLUMNS[self.entity]) | set(self.custom)
        return [column for column in columns if _normal(column) not in known]

    async def location(self, values: dict[str, str], extra: dict[str, Any]) -> None:
        path = values.get("path") or values.get("name")
        if not path:
            raise RowError("Path or Name is required")
        parts = split_path(path)
        if not parts:
            raise RowError("Path or Name is required")
        parent = await location_path(self.session, parts[:-1], self.report)
        found = await _child(self.session, parent, parts[-1])
        part = parts[-1]
        current = found.model_dump() if found else {}
        body = LocationFields.model_validate({
            "name": part,
            "parent_id": parent,
            "kind": _choice(values["kind"], LOCATION_KINDS, "Kind")
            if "kind" in values else current.get("kind", "other"),
            "description": values.get("description", current.get("description")),
            "company_id": await _company(self.session, values["company"], self.report)
            if "company" in values else current.get("company_id"),
            "extra_fields": {**current.get("extra_fields", {}), **extra},
        })  # fmt: skip
        await self._save(
            Location, found, await service._location_values(
                self.session, found.id if found else None, body
            ), "location", " / ".join(parts),
        )  # fmt: skip

    async def company(self, values: dict[str, str], extra: dict[str, Any]) -> None:
        name = values.get("name")
        if not name:
            raise RowError("Name is required")
        found = (
            await self.session.exec(
                select(Company).where(func.lower(Company.name) == name.lower())
            )
        ).first()
        current = found.model_dump() if found else {}
        roles = (
            [
                _choice(part, ROLES, "Roles")
                for part in re.split(r"[,;|]", values["roles"])
                if part.strip()
            ]
            if "roles" in values
            else current.get("roles", [])
        )
        merged: dict[str, Any] = {
            key: current.get(key)
            for key in ("website", "support_url", "support_email", "support_phone",
                        "customer_number", "notes")
        }  # fmt: skip
        merged.update({key: value for key, value in values.items() if key in merged})
        body = CompanyFields.model_validate({
            "name": found.name if found else name,
            "roles": roles,
            **merged,
            "active": _bool(values["active"], "Active")
            if "active" in values else current.get("active", True),
            "extra_fields": {**current.get("extra_fields", {}), **extra},
        })  # fmt: skip
        await self._save(
            Company,
            found,
            await service._company_values(
                self.session, found.id if found else None, body
            ),
            "company",
            body.name,
        )

    async def person(self, values: dict[str, str], extra: dict[str, Any]) -> None:
        name, email = values.get("display_name"), values.get("email")
        if not name and not email:
            raise RowError("Name or Email is required")
        condition = (
            func.lower(func.coalesce(Person.email, "")) == email.lower()
            if email
            else func.lower(Person.display_name) == (name or "").lower()
        )
        matches = (await self.session.exec(select(Person).where(condition))).all()
        if len(matches) > 1:
            raise RowError("Several people match; add their email")
        found = matches[0] if matches else None
        current = found.model_dump() if found else {}
        body = PersonFields.model_validate({
            "display_name": name or current.get("display_name") or email,
            "user_id": current.get("user_id"),
            "email": email or current.get("email"),
            "phone": values.get("phone", current.get("phone")),
            "department": values.get("department", current.get("department")),
            "company_id": await _company(self.session, values["company"], self.report)
            if "company" in values else current.get("company_id"),
            "active": _bool(values["active"], "Active")
            if "active" in values else current.get("active", True),
            "extra_fields": {**current.get("extra_fields", {}), **extra},
        })  # fmt: skip
        await self._save(
            Person,
            found,
            await service._person_values(
                self.session, found.id if found else None, body
            ),
            "person",
            body.display_name,
        )

    async def _save(
        self,
        model: type[Location] | type[Company] | type[Person],
        found: Any,
        values: dict[str, Any],
        kind: str,
        name: str,
    ) -> None:
        if found is None:
            self.session.add(model(**values))
            await self.session.flush()
            self.report.add(kind, name, "created")
        else:
            changed = service._apply(found, values)
            await self.session.flush()
            self.report.add(kind, name, "updated" if changed else "unchanged")


async def import_master_data(
    session: AsyncSession,
    entity: MasterEntity,
    *,
    content: bytes | None,
    filename: str | None,
    text: str | None,
    fmt: MasterFormat,
    dry_run: bool,
    actor: User,
) -> dict[str, Any]:
    """Create or update locations, companies or people (never deletes)."""
    rows = await _rows(content, filename, text, fmt)
    definitions = [
        FieldDefinition.model_validate(raw)
        for raw in await service.field_definitions(session, FIELD_SET[entity])  # type: ignore[arg-type]
    ]
    report = Report()
    master = _Master(session, entity, definitions, report)
    columns = list(dict.fromkeys(column for row in rows for column in row))
    if unknown := master.unknown(columns):
        report.error("Columns", f"Ignored unknown columns: {', '.join(unknown)}")
    handler: Callable[[dict[str, str], dict[str, Any]], Any] = {
        "locations": master.location,
        "companies": master.company,
        "people": master.person,
    }[entity]
    for index, row in enumerate(rows, 1):
        label = f"Row {index}"
        name = row.get("Name") or row.get("name") or row.get("Path") or ""
        if name:
            label += f" ({name[:60]})"
        try:
            values, extra = master.split(row)
            await handler(values, extra)
        except RowError as error:
            report.error(label, str(error))
        except DomainError as error:
            report.error(label, str(error.detail))
        except ValidationError as error:
            report.error(label, _validation_message(error))
    return await _finish(
        session, report, dry_run, actor, f"assets.{entity}.import", entity.title()
    )


def detect_format(filename: str | None, fallback: MasterFormat) -> MasterFormat:
    lower = (filename or "").lower()
    for ending, fmt in (
        (".xlsx", "xlsx"), (".csv", "csv"), (".yaml", "yaml"), (".yml", "yaml"),
        (".json", "json"),
    ):  # fmt: skip
        if lower.endswith(ending):
            return fmt  # type: ignore[return-value]
    return fallback

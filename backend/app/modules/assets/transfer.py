"""CSV/Excel export of asset data and import of assets from spreadsheets.

Exports use readable column headers; custom fields appear under their label.
The same headers are recognised by the import, so an export can be edited and
imported again with the suggested mapping.

Imports are synchronous and limited (`MAX_IMPORT_BYTES`, `MAX_IMPORT_ROWS`);
each row is validated on its own and errors are reported per row. A dry run
checks everything without writing. Rows are written one by one, so a run
stops nothing when one row fails.
"""

import asyncio
import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import IO, Any

from pydantic import ValidationError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.responses import Response

from app.core import tabular
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.assets import service
from app.modules.assets.fields import FieldDefinition, grouped, validate_values
from app.modules.assets.lifecycle import AssetStatus
from app.modules.assets.models import (
    Asset,
    AssetImportProfile,
    AssetImportRun,
    AssetModel,
    AssetType,
    Company,
    Location,
    Person,
)
from app.modules.assets.schemas import (
    AssetCreate,
    AssetImportProfileFields,
    AssetImportSettings,
    AssetUpdate,
    ExportFormat,
)
from app.modules.users.models import User

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 5000
MAX_EXPORT_ROWS = 50_000
MAX_REPORTED_ERRORS = 200
EXTRA = "extra."

# (field key, column header) of the core asset columns, export order.
CORE: list[tuple[str, str]] = [
    ("name", "Name"),
    ("status", "Status"),
    ("asset_tag", "Asset tag"),
    ("serial_number", "Serial number"),
    ("hostname", "Hostname"),
    ("manufacturer", "Manufacturer"),
    ("model", "Model"),
    ("location", "Location"),
    ("person", "Assigned to"),
    ("ownership", "Ownership"),
    ("supplier", "Supplier"),
    ("order_number", "Order number"),
    ("purchase_date", "Purchase date"),
    ("purchase_price", "Purchase price"),
    ("currency", "Currency"),
    ("warranty_end_date", "Warranty until"),
    ("in_service_date", "In service since"),
    ("retired_date", "Retired on"),
    ("notes", "Notes"),
]
LOOKUPS = {"manufacturer", "model", "location", "person", "supplier"}
DATES = {"purchase_date", "warranty_end_date", "in_service_date", "retired_date"}


def _format_response(
    name: str, fmt: ExportFormat, header: list[str], rows: list[list[Any]]
) -> Response:
    if fmt == "csv":
        return tabular.csv_response(name, header, rows)
    return tabular.xlsx_response(name, tabular.to_xlsx(header, rows, title=name))


async def _definitions_for(
    session: AsyncSession, type_id: uuid.UUID | None
) -> list[FieldDefinition]:
    """Custom fields of one type, or of all types (first label per key wins)."""
    statement = select(AssetType).order_by(func.lower(AssetType.name))
    if type_id:
        statement = statement.where(col(AssetType.id) == type_id)
    seen: dict[str, FieldDefinition] = {}
    for kind in (await session.exec(statement)).all():
        for raw in kind.field_definitions:
            definition = FieldDefinition.model_validate(raw)
            seen.setdefault(definition.key, definition)
    return grouped(list(seen.values()))


async def _location_paths(session: AsyncSession) -> dict[uuid.UUID, str]:
    locations = (await session.exec(select(Location))).all()
    by_id = {item.id: item for item in locations}
    paths: dict[uuid.UUID, str] = {}

    def path(item: Location, depth: int = 0) -> str:
        if item.id not in paths:
            parent = by_id.get(item.parent_id) if item.parent_id else None
            paths[item.id] = (
                f"{path(parent, depth + 1)} / {item.name}"
                if parent and depth < 64
                else item.name
            )
        return paths[item.id]

    for item in locations:
        path(item)
    return paths


# Export


async def export_assets(
    session: AsyncSession,
    fmt: ExportFormat,
    filters: dict[str, Any],
) -> Response:
    definitions = await _definitions_for(session, filters.get("type_id"))
    paths = await _location_paths(session)
    companies = {
        item.id: item.name for item in (await session.exec(select(Company))).all()
    }
    header = ["Type", *(label for _, label in CORE), *(d.label for d in definitions)]
    rows: list[list[Any]] = []
    skip = 0
    while skip < MAX_EXPORT_ROWS:
        page = await service.list_assets(session, **filters, skip=skip, limit=500)
        for asset in page["data"]:
            values = {
                **asset,
                "manufacturer": asset["manufacturer_name"],
                "model": asset["model_name"],
                "location": paths.get(asset["location_id"]),
                "person": asset["person_name"],
                "supplier": companies.get(asset["supplier_id"]),
            }
            extra = asset["extra_fields"]
            rows.append(
                [
                    asset["type_name"],
                    *(values.get(key) for key, _ in CORE),
                    *(extra.get(d.key) for d in definitions),
                ]
            )
        skip += 500
        if skip >= page["count"]:
            break
    return await asyncio.to_thread(_format_response, "assets", fmt, header, rows)


async def export_master_data(
    session: AsyncSession, entity: str, fmt: ExportFormat
) -> Response:
    """Locations, companies or people with their custom fields."""
    field_set = {"locations": "location", "companies": "company", "people": "person"}
    definitions = grouped(
        [
            FieldDefinition.model_validate(raw)
            for raw in await service.field_definitions(session, field_set[entity])  # type: ignore[arg-type]
        ]
    )
    companies = {
        item.id: item.name for item in (await session.exec(select(Company))).all()
    }
    header: list[str]
    rows: list[list[Any]] = []
    if entity == "locations":
        paths = await _location_paths(session)
        header = ["Path", "Name", "Kind", "Operated by", "Description"]
        for item in (await session.exec(select(Location))).all():
            rows.append(
                [
                    paths[item.id],
                    item.name,
                    item.kind,
                    companies.get(item.company_id) if item.company_id else None,
                    item.description,
                    *(item.extra_fields.get(d.key) for d in definitions),
                ]
            )
        rows.sort(key=lambda row: str(row[0]).lower())
    elif entity == "companies":
        header = [
            "Name", "Roles", "Website", "Support portal", "Support email",
            "Support phone", "Customer number", "Active", "Notes",
        ]  # fmt: skip
        statement = select(Company).order_by(func.lower(Company.name))
        for company in (await session.exec(statement)).all():
            rows.append(
                [
                    company.name,
                    company.roles,
                    company.website,
                    company.support_url,
                    company.support_email,
                    company.support_phone,
                    company.customer_number,
                    company.active,
                    company.notes,
                    *(company.extra_fields.get(d.key) for d in definitions),
                ]
            )
    else:
        header = ["Name", "Email", "Phone", "Department", "Company", "Active"]
        people = select(Person).order_by(func.lower(Person.display_name))
        for person in (await session.exec(people)).all():
            rows.append(
                [
                    person.display_name,
                    person.email,
                    person.phone,
                    person.department,
                    companies.get(person.company_id) if person.company_id else None,
                    person.active,
                    *(person.extra_fields.get(d.key) for d in definitions),
                ]
            )
    header += [d.label for d in definitions]
    return await asyncio.to_thread(_format_response, entity, fmt, header, rows)


# Import: reading and mapping


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


async def import_fields(
    session: AsyncSession, type_id: uuid.UUID | None
) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = [
        {"key": key, "label": label, "required": key == "name"} for key, label in CORE
    ]
    if type_id:
        for definition in await _definitions_for(session, type_id):
            fields.append(
                {
                    "key": f"{EXTRA}{definition.key}",
                    "label": definition.label,
                    "required": definition.required and definition.default is None,
                }
            )
    return fields


def suggest_mapping(columns: list[str], fields: list[dict[str, Any]]) -> dict[str, str]:
    """Match headers to fields by label or key, ignoring case and punctuation."""
    names: dict[str, str] = {}
    for item in fields:
        names.setdefault(_normal(item["label"]), item["key"])
        names.setdefault(_normal(item["key"].removeprefix(EXTRA)), item["key"])
    suggestion: dict[str, str] = {}
    for column in columns:
        key = names.get(_normal(column))
        if key and key not in suggestion.values():
            suggestion[column] = key
    return suggestion


async def _read(source: IO[bytes], filename: str, sheet: str | None) -> tabular.Table:
    content = await asyncio.to_thread(source.read, MAX_IMPORT_BYTES + 1)
    if len(content) > MAX_IMPORT_BYTES:
        raise DomainError(status_code=413, detail="Import files are limited to 5 MiB")
    if not content:
        raise DomainError(status_code=422, detail="File is empty")
    return await asyncio.to_thread(
        tabular.read_table, content, filename, sheet, MAX_IMPORT_ROWS
    )


async def inspect(
    session: AsyncSession,
    source: IO[bytes],
    filename: str,
    sheet: str | None,
    type_id: uuid.UUID | None,
) -> dict[str, Any]:
    table = await _read(source, filename, sheet)
    fields = await import_fields(session, type_id)
    return {
        "filename": filename,
        "sheets": table.sheets,
        "sheet": table.sheet,
        "columns": table.header,
        "sample": table.rows[:10],
        "row_count": len(table.rows),
        "fields": fields,
        "suggested": suggest_mapping(table.header, fields),
    }


# Import: value conversion


class RowError(Exception):
    pass


def _number(text: str) -> Decimal:
    value = re.sub(r"[^\d,.\-]", "", text)
    if "," in value and "." in value:
        # The last separator is the decimal one: 1.234,56 or 1,234.56
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        value = value.replace(",", ".")
    try:
        return Decimal(value)
    except InvalidOperation:
        raise RowError(f"{text!r} is not a number") from None


def _date(text: str) -> date:
    for pattern in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise RowError(f"{text!r} is not a date (YYYY-MM-DD or DD.MM.YYYY)")


TRUE = {"yes", "y", "true", "1", "x", "ja", "j", "on", "✓"}
FALSE = {"no", "n", "false", "0", "nein", "off", "-"}


def _extra(definition: FieldDefinition, text: str) -> Any:
    match definition.type:
        case "number":
            value = _number(text)
            return int(value) if value == value.to_integral() else float(value)
        case "bool":
            lowered = text.strip().lower()
            if lowered in TRUE:
                return True
            if lowered in FALSE:
                return False
            raise RowError(f"{definition.label}: {text!r} is not yes or no")
        case "date":
            return _date(text).isoformat()
        case "select":
            return _option(definition, text)
        case "multiselect":
            return [
                _option(definition, part)
                for part in re.split(r"[,;|]", text)
                if part.strip()
            ]
        case _:
            return text


def _option(definition: FieldDefinition, text: str) -> str:
    wanted = text.strip().lower()
    for option in definition.options:
        if option.lower() == wanted:
            return option
    raise RowError(f"{definition.label}: {text!r} is not one of the options")


def _choice(text: str, values: dict[str, str], label: str) -> str:
    wanted = _normal(text)
    for value, name in values.items():
        if wanted in (_normal(value), _normal(name)):
            return value
    raise RowError(f"{label}: {text!r} is unknown")


# Import: running


class _Lookups:
    """Name → id caches; creates missing master data when allowed."""

    def __init__(
        self, session: AsyncSession, type_id: uuid.UUID, create: bool, write: bool
    ):
        self.session, self.type_id, self.create, self.write = (
            session,
            type_id,
            create,
            write,
        )
        self.companies: dict[str, uuid.UUID] = {}
        self.models: dict[str, uuid.UUID] = {}
        self.people: dict[str, uuid.UUID] = {}
        self.locations: dict[str, uuid.UUID] = {}
        self.placeholder = uuid.UUID(int=0)

    async def load(self) -> None:
        for company in (await self.session.exec(select(Company))).all():
            self.companies[company.name.lower()] = company.id
        statement = select(AssetModel).where(col(AssetModel.type_id) == self.type_id)
        for model in (await self.session.exec(statement)).all():
            self.models[model.name.lower()] = model.id
        for person in (await self.session.exec(select(Person))).all():
            self.people[person.display_name.lower()] = person.id
            if person.email:
                self.people.setdefault(person.email.lower(), person.id)
        for location_id, path in (await _location_paths(self.session)).items():
            self.locations[path.lower()] = location_id
            self.locations.setdefault(path.split(" / ")[-1].lower(), location_id)

    def _missing(self, label: str, text: str) -> uuid.UUID:
        if not self.create:
            raise RowError(f"{label} {text!r} does not exist")
        return self.placeholder

    async def company(self, text: str, role: str) -> uuid.UUID:
        key = text.lower()
        if key in self.companies:
            return self.companies[key]
        found = self._missing("Company", text)
        if self.write:
            company = Company(name=text[:128], roles=[role])
            self.session.add(company)
            await commit(self.session)
            found = company.id
        self.companies[key] = found
        return found

    async def model(self, text: str, manufacturer: uuid.UUID | None) -> uuid.UUID:
        key = text.lower()
        if key in self.models:
            return self.models[key]
        found = self._missing("Model", text)
        if self.write:
            model = AssetModel(
                name=text[:128],
                type_id=self.type_id,
                manufacturer_id=manufacturer
                if manufacturer != self.placeholder
                else None,
            )
            self.session.add(model)
            await commit(self.session)
            found = model.id
        self.models[key] = found
        return found

    async def person(self, text: str) -> uuid.UUID:
        key = text.lower()
        if key in self.people:
            return self.people[key]
        found = self._missing("Person", text)
        if self.write:
            person = Person(display_name=text[:255])
            self.session.add(person)
            await commit(self.session)
            found = person.id
        self.people[key] = found
        return found

    async def location(self, text: str) -> uuid.UUID:
        """`Building / Room` creates the missing levels."""
        parts = [part.strip() for part in text.split("/") if part.strip()]
        key = " / ".join(parts).lower()
        if key in self.locations:
            return self.locations[key]
        found = self._missing("Location", text)
        if self.write:
            parent: uuid.UUID | None = None
            for depth in range(len(parts)):
                prefix = " / ".join(parts[: depth + 1]).lower()
                if prefix in self.locations:
                    parent = self.locations[prefix]
                    continue
                location = Location(name=parts[depth][:128], parent_id=parent)
                self.session.add(location)
                await commit(self.session)
                parent = self.locations[prefix] = location.id
            found = parent or found
        self.locations[key] = found
        return found


async def _existing(
    session: AsyncSession, type_id: uuid.UUID, match_on: list[str]
) -> dict[str, dict[str, uuid.UUID]]:
    """Lookup tables per match field (asset tag, serial, hostname, custom)."""
    tables: dict[str, dict[str, uuid.UUID]] = {key: {} for key in match_on}
    rows = (await session.exec(select(Asset))).all()
    for asset in rows:
        for key in match_on:
            if key.startswith(EXTRA):
                if asset.type_id != type_id:
                    continue
                value = asset.extra_fields.get(key.removeprefix(EXTRA))
            else:
                value = getattr(asset, key, None)
            if value not in (None, ""):
                tables[key].setdefault(str(value).strip().lower(), asset.id)
    return tables


async def run_import(
    session: AsyncSession,
    source: IO[bytes],
    filename: str,
    settings: AssetImportSettings,
    actor: User,
) -> dict[str, Any]:
    asset_type = await session.get(AssetType, settings.type_id)
    if asset_type is None:
        raise DomainError(status_code=422, detail="Asset type does not exist")
    fields = {item["key"] for item in await import_fields(session, settings.type_id)}
    unknown = sorted(set(settings.mapping.values()) - fields)
    if unknown:
        raise DomainError(
            status_code=422, detail=f"Unknown target fields: {', '.join(unknown)}"
        )
    if "name" not in settings.mapping.values():
        raise DomainError(status_code=422, detail="Map a column to Name")
    for key in settings.match_on:
        if key not in ("asset_tag", "serial_number", "hostname") and key not in fields:
            raise DomainError(status_code=422, detail=f"Cannot match on {key}")
    table = await _read(source, filename, settings.sheet)
    missing = sorted(set(settings.mapping) - set(table.header))
    if missing:
        raise DomainError(
            status_code=422, detail=f"Columns not in the file: {', '.join(missing)}"
        )
    definitions = {
        definition.key: definition
        for definition in (
            FieldDefinition.model_validate(raw) for raw in asset_type.field_definitions
        )
    }
    write = not settings.dry_run
    lookups = _Lookups(session, settings.type_id, settings.create_missing, write)
    await lookups.load()
    existing = await _existing(session, settings.type_id, settings.match_on)
    index = {column: position for position, column in enumerate(table.header)}
    run = AssetImportRun(
        profile_id=settings.profile_id,
        filename=filename[:255],
        dry_run=settings.dry_run,
        total_rows=len(table.rows),
        created_by_id=actor.id,
    )
    errors: list[dict[str, Any]] = []
    seen: set[uuid.UUID] = set()

    for number, row in enumerate(table.rows, start=2):
        try:
            values: dict[str, str] = {
                field: row[index[column]].strip()
                for column, field in settings.mapping.items()
                if row[index[column]].strip()
            }
            outcome = await _import_row(
                session,
                settings,
                values,
                definitions,
                asset_type.field_definitions,
                lookups,
                existing,
                seen,
                actor,
            )
        except RowError as error:
            errors.append({"row": number, "message": str(error)})
            continue
        except DomainError as error:
            await session.rollback()
            errors.append({"row": number, "message": error.detail})
            continue
        except ValidationError as error:
            first = error.errors()[0]
            location = ".".join(str(part) for part in first["loc"])
            errors.append({"row": number, "message": f"{location}: {first['msg']}"})
            continue
        if outcome == "created":
            run.created_count += 1
        elif outcome == "updated":
            run.updated_count += 1
        else:
            run.skipped_count += 1

    run.error_count = len(errors)
    run.errors = errors[:MAX_REPORTED_ERRORS]
    run.finished_at = get_datetime_utc()
    session.add(run)
    await commit(session)
    await session.refresh(run)
    return run.model_dump()


async def _import_row(
    session: AsyncSession,
    settings: AssetImportSettings,
    values: dict[str, str],
    definitions: dict[str, FieldDefinition],
    raw_definitions: list[dict[str, Any]],
    lookups: _Lookups,
    existing: dict[str, dict[str, uuid.UUID]],
    seen: set[uuid.UUID],
    actor: User,
) -> str:
    if not values.get("name"):
        raise RowError("Name is empty")
    # Find the asset this row updates
    match: uuid.UUID | None = None
    for key in settings.match_on:
        value = values.get(key)
        if value:
            match = existing.get(key, {}).get(value.lower())
            if match:
                break
    if match and settings.on_duplicate == "skip":
        return "skipped"
    if match and match in seen:
        raise RowError("Matches the same asset as an earlier row")

    data: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for key, text in values.items():
        if key.startswith(EXTRA):
            extra[key.removeprefix(EXTRA)] = _extra(
                definitions[key.removeprefix(EXTRA)], text
            )
        elif key in DATES:
            data[key] = _date(text)
        elif key == "purchase_price":
            data[key] = _number(text)
        elif key == "status":
            data[key] = _choice(
                text, {status.value: status.value for status in AssetStatus}, "Status"
            )
        elif key == "ownership":
            data[key] = _choice(
                text,
                {
                    "owned": "owned",
                    "leased": "leased",
                    "rented": "rented",
                    "cloud": "cloud",
                },
                "Ownership",
            )
        elif key == "currency":
            data[key] = text.upper()
        elif key not in LOOKUPS:
            data[key] = text
    if "manufacturer" in values:
        data["manufacturer_id"] = await lookups.company(
            values["manufacturer"], "manufacturer"
        )
    if "supplier" in values:
        data["supplier_id"] = await lookups.company(values["supplier"], "supplier")
    if "model" in values:
        data["model_id"] = await lookups.model(
            values["model"], data.get("manufacturer_id")
        )
    if "location" in values:
        data["location_id"] = await lookups.location(values["location"])
    if "person" in values:
        data["person_id"] = await lookups.person(values["person"])

    if not lookups.write:
        # Dry run: references may be placeholders for records to be created.
        # Updates keep stored values, so only the given ones must be valid.
        partial = [{**item, "required": False} for item in raw_definitions]
        validate_values(partial if match else raw_definitions, extra)
        if match:
            seen.add(match)
            return "updated"
        AssetCreate.model_validate(
            {
                **{k: v for k, v in data.items() if not str(k).endswith("_id")},
                "type_id": settings.type_id,
                "status": data.get("status", settings.default_status),
            }
        )
        return "created"

    if match:
        current = await service.get_asset(session, match)
        if current["type_id"] != settings.type_id:
            raise RowError("Matches an asset of another type")
        status = data.pop("status", None)
        update = AssetUpdate.model_validate(
            {
                **{
                    key: current[key]
                    for key in AssetUpdate.model_fields
                    if key in current
                },
                **data,
                "extra_fields": {**current["extra_fields"], **extra},
            }
        )
        await service.update_asset(session, match, update, actor, source="import")
        if status and status != current["status"]:
            # Imports set the status directly (no transition rules).
            asset = await session.get(Asset, match)
            assert asset is not None
            asset.status = status
            await commit(session)
        seen.add(match)
        return "updated"

    body = AssetCreate.model_validate(
        {
            **data,
            "type_id": settings.type_id,
            "status": data.get("status", settings.default_status),
            "extra_fields": extra,
        }
    )
    created = await service.create_asset(session, body, actor, source="import")
    for key in settings.match_on:
        value = (
            extra.get(key.removeprefix(EXTRA))
            if key.startswith(EXTRA)
            else created.get(key)
        )
        if value not in (None, ""):
            existing.setdefault(key, {})[str(value).strip().lower()] = created["id"]
    seen.add(created["id"])
    return "created"


# Profiles and runs


async def list_profiles(session: AsyncSession) -> dict[str, Any]:
    rows = (
        await session.exec(
            select(AssetImportProfile).order_by(func.lower(AssetImportProfile.name))
        )
    ).all()
    return {"data": rows}


async def save_profile(
    session: AsyncSession, profile_id: uuid.UUID | None, body: AssetImportProfileFields
) -> AssetImportProfile:
    profile = await session.get(AssetImportProfile, profile_id) if profile_id else None
    if profile_id and profile is None:
        raise DomainError(status_code=404, detail="Import profile not found")
    duplicate = (
        await session.exec(
            select(AssetImportProfile.id).where(
                func.lower(AssetImportProfile.name) == body.name.lower(),
                AssetImportProfile.id != profile_id,
            )
        )
    ).first()
    if duplicate:
        raise DomainError(status_code=409, detail="A profile with this name exists")
    if profile is None:
        profile = AssetImportProfile(name=body.name)
        session.add(profile)
    profile.name = body.name
    profile.type_id = body.type_id
    profile.mapping = body.mapping
    profile.options = body.options.model_dump(mode="json")
    profile.updated_at = get_datetime_utc()
    await commit(session)
    await session.refresh(profile)
    return profile


async def delete_profile(session: AsyncSession, profile_id: uuid.UUID) -> None:
    profile = await session.get(AssetImportProfile, profile_id)
    if profile is None:
        raise DomainError(status_code=404, detail="Import profile not found")
    await session.delete(profile)
    await commit(session)


async def list_runs(session: AsyncSession, limit: int) -> dict[str, Any]:
    rows = (
        await session.exec(
            select(AssetImportRun)
            .order_by(col(AssetImportRun.started_at).desc())
            .limit(limit)
        )
    ).all()
    return {"data": rows}

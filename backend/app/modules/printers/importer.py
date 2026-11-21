"""CSV import of printers (superusers) and the list of printer groups."""

import csv
import io
from typing import Any

from pydantic import ValidationError
from sqlalchemy import case
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.printers.models import Printer
from app.modules.printers.schemas import ImportResult, ImportRow, PrinterCreate
from app.modules.printers.service import notify_dashboard

MAX_BYTES = 1024 * 1024
MAX_ROWS = 1000
# Columns copied into provider_parms when present.
CONNECTION_COLUMNS = ("url", "api_key", "username", "password", "storage")
ALIASES = {
    "ip": "url",
    "host": "url",
    "type": "provider",
    "variant": "provider_variant",
    "tools": "tool_count",
}


async def list_groups(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await session.exec(
            select(
                Printer.group,
                func.count(),
                func.sum(case((col(Printer.is_active), 1), else_=0)),
            )
            .where(col(Printer.group).is_not(None), Printer.group != "")
            .group_by(Printer.group)
            .order_by(Printer.group)
        )
    ).all()
    return [
        {"name": name, "printers": total, "active": int(active or 0)}
        for name, total, active in rows
    ]


def _url(value: str) -> str:
    value = value.strip()
    return value if "://" in value else f"http://{value}"


def parse_rows(
    content: bytes,
    required: str = "name",
    aliases: dict[str, str] = ALIASES,
    max_rows: int = MAX_ROWS,
) -> list[tuple[int, dict[str, str]]]:
    if len(content) > MAX_BYTES:
        raise DomainError(status_code=413, detail="CSV file is too large (max 1 MiB)")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DomainError(status_code=422, detail="CSV must be UTF-8 encoded") from None
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise DomainError(status_code=422, detail="CSV has no header row")
    header = {
        name: aliases.get(name.strip().lower(), name.strip().lower())
        for name in reader.fieldnames
        if name
    }
    if required not in header.values():
        raise DomainError(status_code=422, detail=f"CSV needs a '{required}' column")
    rows: list[tuple[int, dict[str, str]]] = []
    for number, raw in enumerate(reader, start=2):
        if len(rows) >= max_rows:
            raise DomainError(status_code=422, detail=f"At most {max_rows} rows")
        values = {
            header[key]: (value or "").strip()
            for key, value in raw.items()
            if key in header and isinstance(value, str)
        }
        if any(values.values()):
            rows.append((number, values))
    return rows


def to_printer(values: dict[str, str]) -> PrinterCreate:
    provider = (values.get("provider") or "moonraker").lower()
    parms: dict[str, str] = {}
    for key in CONNECTION_COLUMNS:
        if values.get(key):
            parms[key] = _url(values[key]) if key == "url" else values[key]
    return PrinterCreate(
        name=values.get("name", ""),
        provider=provider,
        provider_variant=values.get("provider_variant")
        or ("default" if provider == "moonraker" else None),
        model=values.get("model") or None,
        group=values.get("group") or None,
        notes=values.get("notes", ""),
        tool_count=values.get("tool_count") or 1,
        provider_parms=parms,
    )


async def import_csv(
    session: AsyncSession, content: bytes, dry_run: bool
) -> ImportResult:
    """Create printers from CSV rows; existing names (case-insensitive) are skipped."""
    existing = {
        name.lower() for name in (await session.exec(select(Printer.name))).all()
    }
    result = ImportResult(dry_run=dry_run, created=0, rows=[])
    for number, values in parse_rows(content):
        name = values.get("name") or None
        try:
            body = to_printer(values)
        except ValidationError as exc:
            error = exc.errors()[0]
            field = ".".join(str(part) for part in error["loc"])
            result.rows.append(
                ImportRow(
                    row=number,
                    name=name,
                    status="invalid",
                    error=f"{field}: {error['msg']}",
                )
            )
            continue
        if body.name.lower() in existing:
            result.rows.append(ImportRow(row=number, name=body.name, status="exists"))
            continue
        existing.add(body.name.lower())
        if not dry_run:
            session.add(Printer.model_validate(body))
            result.created += 1
        result.rows.append(
            ImportRow(
                row=number, name=body.name, status="ready" if dry_run else "created"
            )
        )
    if not dry_run and result.created:
        await commit(session)
        await notify_dashboard()
    return result

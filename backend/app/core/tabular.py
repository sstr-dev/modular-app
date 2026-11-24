"""CSV and Excel (`.xlsx`) export and import helpers shared by modules.

Exports: UTF-8 CSV with BOM (opens correctly in spreadsheet programs) or an
`.xlsx` workbook. Text starting with a formula character is prefixed with `'`
so spreadsheets do not evaluate it.

Imports read the first rows of a CSV (delimiter detected) or one sheet of an
`.xlsx` file as text cells. `openpyxl` is synchronous: call `read_table` and
`to_xlsx` through `asyncio.to_thread` in request handlers. Workbooks are read
with values only (no formulas, no macros).
"""

import csv
import io
import json
import uuid
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

import yaml
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook

from app.core.exceptions import DomainError

FORMULA = ("=", "+", "-", "@", "\t", "\r")
CSV_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {}}, "description": "CSV file"}
}
TABLE_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "text/csv": {},
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
        },
        "description": "CSV or Excel file",
    }
}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def cell(value: Any) -> Any:
    """Plain value for one exported cell (formula-safe)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    if isinstance(value, str) and value.startswith(FORMULA):
        return f"'{value}"
    return value


def to_csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) for value in row])
    return "﻿" + buffer.getvalue()


def to_xlsx(
    header: Sequence[str], rows: Iterable[Sequence[Any]], title: str = "Export"
) -> bytes:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(title[:31] or "Export")
    sheet.append([cell(name) for name in header])
    for row in rows:
        sheet.append([cell(value) for value in row])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _stamped(name: str, extension: str) -> str:
    return f"{name}-{datetime.now(UTC).strftime('%Y%m%d-%H%M')}.{extension}"


def csv_response(
    name: str, header: Sequence[str], rows: Iterable[Sequence[Any]]
) -> Response:
    return Response(
        to_csv(header, rows),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{_stamped(name, "csv")}"'
        },
    )


def xlsx_response(name: str, content: bytes) -> Response:
    return Response(
        content,
        media_type=XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{_stamped(name, "xlsx")}"'
        },
    )


# Import


@dataclass
class Table:
    """Text cells of one sheet; `sheets` lists all sheet names of a workbook."""

    header: list[str]
    rows: list[list[str]]
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return (
            value.date().isoformat()
            if value.time() == time()
            else value.isoformat(timespec="seconds")
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header(cells: list[str]) -> list[str]:
    """Unique, non-empty column names ("Column 3" for empty ones)."""
    names: list[str] = []
    for index, name in enumerate(cells, start=1):
        base = name or f"Column {index}"
        candidate, counter = base, 2
        while candidate in names:
            candidate, counter = f"{base} ({counter})", counter + 1
        names.append(candidate)
    return names


def _finish(raw: list[list[str]], max_rows: int) -> tuple[list[str], list[list[str]]]:
    while raw and not any(raw[0]):
        raw.pop(0)
    if not raw:
        raise DomainError(status_code=422, detail="The file contains no rows")
    header = _header(raw[0])
    rows = [row for row in raw[1:] if any(row)]
    if len(rows) > max_rows:
        raise DomainError(status_code=413, detail=f"At most {max_rows} rows per import")
    width = len(header)
    return header, [(row + [""] * width)[:width] for row in rows]


def _read_csv(content: bytes, max_rows: int) -> Table:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodes almost anything
        raise DomainError(status_code=422, detail="Unknown text encoding")
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    raw = [
        [value.strip() for value in row]
        for row in csv.reader(io.StringIO(text), dialect)
    ]
    header, rows = _finish(raw, max_rows)
    return Table(header=header, rows=rows)


def _read_xlsx(content: bytes, sheet: str | None, max_rows: int) -> Table:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
        raise DomainError(
            status_code=422, detail="Not a readable .xlsx file"
        ) from error
    try:
        names = list(workbook.sheetnames)
        name = sheet or names[0]
        if name not in names:
            raise DomainError(status_code=422, detail=f"Sheet {name!r} not found")
        raw: list[list[str]] = []
        for row in workbook[name].iter_rows(values_only=True):
            raw.append([_text(value) for value in row])
            if len(raw) > max_rows + 50:  # header and blank lines
                break
    finally:
        workbook.close()
    header, rows = _finish(raw, max_rows)
    return Table(header=header, rows=rows, sheets=names, sheet=name)


def _cell_text(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_cell_text(item) for item in value)
    return _text(value)


def _read_document(content: bytes, json_format: bool, max_rows: int) -> Table:
    """A YAML or JSON list of mappings as a table: keys become columns (in
    order of appearance), nested mappings `stock: {Office: 5}` become
    columns `stock: Office`, lists are joined with ", "."""
    text = content.decode("utf-8-sig", errors="replace")
    try:
        data = json.loads(text) if json_format else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        kind = "JSON" if json_format else "YAML"
        raise DomainError(status_code=422, detail=f"Invalid {kind}: {error}") from None
    if isinstance(data, dict) and len(data) == 1:
        data = next(iter(data.values()))  # e.g. `assets: [...]`
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise DomainError(
            status_code=422, detail="Expected a list of entries (key: value)"
        )
    rows: list[dict[str, str]] = []
    for item in data:
        row: dict[str, str] = {}
        for key, value in item.items():
            if isinstance(value, dict):
                for sub, inner in value.items():
                    row[f"{key}: {sub}"] = _cell_text(inner)
            else:
                row[str(key)] = _cell_text(value)
        rows.append(row)
    if not rows:
        raise DomainError(status_code=422, detail="The text contains no entries")
    if len(rows) > max_rows:
        raise DomainError(status_code=413, detail=f"At most {max_rows} rows per import")
    header = list(dict.fromkeys(key for row in rows for key in row))
    return Table(
        header=header, rows=[[row.get(key, "") for key in header] for row in rows]
    )


def read_table(
    content: bytes, filename: str, sheet: str | None = None, max_rows: int = 5000
) -> Table:
    """Parse an uploaded CSV, .xlsx, YAML or JSON file (by extension; .xlsx
    also by zip signature)."""
    lower = filename.lower()
    if lower.endswith((".yaml", ".yml", ".json")):
        return _read_document(content, lower.endswith(".json"), max_rows)
    if lower.endswith(".xlsm"):
        raise DomainError(
            status_code=422, detail="Workbooks with macros are not accepted"
        )
    if lower.endswith(".xlsx") or content.startswith(b"PK\x03\x04"):
        return _read_xlsx(content, sheet, max_rows)
    if lower.endswith(".xls"):
        raise DomainError(status_code=422, detail="Save old .xls files as .xlsx or CSV")
    return _read_csv(content, max_rows)

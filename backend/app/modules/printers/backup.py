"""Export and restore printer-domain data as one JSON document (superusers).

Restore is additive: missing records are created by ID, existing ones are kept
unless `overwrite` is set. Connection settings of existing printers are never
replaced, so agent assignments and printer versions stay valid. Print file
contents are not part of the backup; restored file records need their files in
PRINT_FILES_DIR.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.agent_config import refresh_assignments
from app.modules.printers.models import (
    FilamentColor,
    FilamentType,
    Printer,
    PrinterCostSettings,
    PrinterLogEntry,
    PrintFile,
    PrintJob,
)
from app.modules.printers.schemas import PrinterPublic
from app.modules.printers.service import notify_dashboard

FORMAT = "modular-app.printers"
# Restore order respects foreign keys.
TABLES: dict[str, type] = {
    "cost_settings": PrinterCostSettings,
    "filament_types": FilamentType,
    "filament_colors": FilamentColor,
    "printers": Printer,
    "print_jobs": PrintJob,
    "printer_log": PrinterLogEntry,
    "print_files": PrintFile,
}
# Fields restored on overwrite of an existing printer (no connection settings).
PRINTER_FIELDS = (
    "name",
    "model",
    "notes",
    "group",
    "is_active",
    "is_held",
    "decommissioned_at",
    "decommission_note",
    "loaded_material",
    "loaded_color",
    "tool_count",
    "tool_slots",
    "spool_provider",
    "spool_id",
    "power_watts",
    "hourly_rate",
    "energy_meter",
)

router = APIRouter(
    prefix="/printer-backup",
    tags=["printers"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)


class Backup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["modular-app.printers"] = FORMAT
    version: Literal[1] = 1
    exported_at: datetime
    includes_credentials: bool = False
    cost_settings: list[dict[str, Any]] = Field(default_factory=list)
    filament_types: list[dict[str, Any]] = Field(default_factory=list)
    filament_colors: list[dict[str, Any]] = Field(default_factory=list)
    printers: list[dict[str, Any]] = Field(default_factory=list)
    print_jobs: list[dict[str, Any]] = Field(default_factory=list)
    printer_log: list[dict[str, Any]] = Field(default_factory=list)
    print_files: list[dict[str, Any]] = Field(default_factory=list)


class RestoreCounts(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    created: int = 0
    updated: int = 0
    skipped: int = 0


class RestoreResult(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    tables: dict[str, RestoreCounts]


def export_printer(printer: Printer, credentials: bool) -> dict:
    data = printer.model_dump(mode="json")
    if not credentials:
        # Keep non-secret connection settings (URL, WebSocket options) only.
        data["provider_parms"] = PrinterPublic.editable_settings(printer.provider_parms)
    return data


async def export_backup(session: AsyncSession, credentials: bool) -> Backup:
    values: dict[str, list[dict]] = {}
    for key, model in TABLES.items():
        rows = (await session.exec(select(model))).all()
        values[key] = [
            export_printer(row, credentials)
            if model is Printer
            else row.model_dump(mode="json")
            for row in rows
        ]
    return Backup(
        exported_at=get_datetime_utc(), includes_credentials=credentials, **values
    )


def upgrade_record(key: str, raw: dict) -> dict:
    """Map fields of older backups (single Spoolman spool) to the current model."""
    raw = dict(raw)
    if key == "printers" and "spoolman_spool_id" in raw:
        spool_id = raw.pop("spoolman_spool_id")
        raw.setdefault("spool_id", spool_id)
        raw.setdefault("spool_provider", "spoolman" if spool_id is not None else None)
    if key == "print_jobs" and (
        "spoolman_spool_id" in raw or "spoolman_reported_mm" in raw
    ):
        spool_id = raw.pop("spoolman_spool_id", None)
        reported = raw.pop("spoolman_reported_mm", None)
        if reported is not None and "filament_usage" not in raw:
            raw["filament_usage"] = [
                {
                    "tool": 0,
                    "used_mm": reported,
                    "spool_provider": "spoolman",
                    "spool_id": spool_id,
                    "reported": True,
                }
            ]
            raw.setdefault("usage_recorded_at", raw.get("finished_at"))
    return raw


async def restore_backup(
    session: AsyncSession, backup: Backup, overwrite: bool
) -> RestoreResult:
    result: dict[str, RestoreCounts] = {}
    changed_printers: list[Printer] = []
    for key, model in TABLES.items():
        counts = result.setdefault(key, RestoreCounts())
        for raw in getattr(backup, key):
            raw = upgrade_record(key, raw)
            try:
                record = model.model_validate(raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"Invalid entry in {key}"
                ) from exc
            existing = await session.get(model, record.id)
            if existing is None:
                if model is Printer:
                    record.version = 1
                session.add(record)
                counts.created += 1
            elif not overwrite:
                counts.skipped += 1
            else:
                fields = (
                    PRINTER_FIELDS
                    if model is Printer
                    else [
                        name
                        for name in raw
                        if name != "id" and name in model.model_fields
                    ]
                )
                for name in fields:
                    if name in raw:
                        setattr(existing, name, getattr(record, name))
                session.add(existing)
                if model is Printer:
                    changed_printers.append(existing)
                counts.updated += 1
        # Flush per table so later tables can reference earlier rows.
        await session.flush()
    for printer in changed_printers:
        # Names appear in agent instance configuration.
        await refresh_assignments(session, printer)
    await commit(session)
    await notify_dashboard()
    return RestoreResult(tables=result)


@router.get("/", response_model=Backup)
async def download_backup(
    session: SessionDep,
    include_credentials: Annotated[bool, Query()] = False,
) -> Backup:
    """Printer-domain data as JSON. Credentials only when explicitly requested."""
    return await export_backup(session, include_credentials)


@router.post("/restore", response_model=RestoreResult)
async def upload_backup(
    body: Backup,
    session: SessionDep,
    overwrite: Annotated[bool, Query()] = False,
) -> RestoreResult:
    """Create missing records; with overwrite, update existing ones (not connections)."""
    return await restore_backup(session, body, overwrite)

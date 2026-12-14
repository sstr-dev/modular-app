"""Export and restore printer-domain data (superusers).

Two formats: a JSON document with records only, and a ZIP archive with the
same document (`backup.json`) plus file contents (`files/<namespace>/<sha256>`).
Restoring an archive verifies each file's hash before storing it.

Restore is additive: missing records are created by ID, existing ones are kept
unless `overwrite` is set. Connection settings of existing printers are never
replaced, so agent assignments and printer versions stay valid.
"""

import asyncio
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, BinaryIO, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import inspect as sa_inspect
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.background import BackgroundTask

from app.core import storage
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.models import ORMModel
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.maintenance.models import MaintenanceTask
from app.modules.printers.agent_config import refresh_assignments
from app.modules.printers.config import get_settings
from app.modules.printers.files import service as print_files
from app.modules.printers.models import (
    FilamentColor,
    FilamentProfile,
    FilamentType,
    LocalSpool,
    NfcReaderSetting,
    Printer,
    PrinterCostSettings,
    PrinterLogEntry,
    PrintFile,
    PrintJob,
    PrintMedia,
    SpoolThreshold,
    TagBinding,
)
from app.modules.printers.schemas import PrinterPublic
from app.modules.printers.service import notify_dashboard
from app.modules.production.models import Dispatch, Part, PartFile, Project

FORMAT = "modular-app.printers"
# Restore order respects foreign keys.
TABLES: dict[str, type[ORMModel]] = {
    "cost_settings": PrinterCostSettings,
    "filament_types": FilamentType,
    "filament_colors": FilamentColor,
    "filament_profiles": FilamentProfile,
    "local_spools": LocalSpool,
    "printers": Printer,
    "print_jobs": PrintJob,
    "print_media": PrintMedia,
    "printer_log": PrinterLogEntry,
    "maintenance_tasks": MaintenanceTask,
    "print_files": PrintFile,
    "spool_thresholds": SpoolThreshold,
    "tag_bindings": TagBinding,
    "nfc_readers": NfcReaderSetting,
    "production_projects": Project,
    "production_parts": Part,
    "production_part_files": PartFile,
    "production_dispatches": Dispatch,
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
    "profile_id",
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
    format: Literal["modular-app.printers"] = "modular-app.printers"
    version: Literal[1] = 1
    exported_at: datetime
    includes_credentials: bool = False
    cost_settings: list[dict[str, Any]] = Field(default_factory=list)
    filament_types: list[dict[str, Any]] = Field(default_factory=list)
    filament_colors: list[dict[str, Any]] = Field(default_factory=list)
    filament_profiles: list[dict[str, Any]] = Field(default_factory=list)
    local_spools: list[dict[str, Any]] = Field(default_factory=list)
    printers: list[dict[str, Any]] = Field(default_factory=list)
    print_jobs: list[dict[str, Any]] = Field(default_factory=list)
    print_media: list[dict[str, Any]] = Field(default_factory=list)
    printer_log: list[dict[str, Any]] = Field(default_factory=list)
    maintenance_tasks: list[dict[str, Any]] = Field(default_factory=list)
    print_files: list[dict[str, Any]] = Field(default_factory=list)
    spool_thresholds: list[dict[str, Any]] = Field(default_factory=list)
    tag_bindings: list[dict[str, Any]] = Field(default_factory=list)
    nfc_readers: list[dict[str, Any]] = Field(default_factory=list)
    production_projects: list[dict[str, Any]] = Field(default_factory=list)
    production_parts: list[dict[str, Any]] = Field(default_factory=list)
    production_part_files: list[dict[str, Any]] = Field(default_factory=list)
    production_dispatches: list[dict[str, Any]] = Field(default_factory=list)
    # Archive only: referenced contents that were not in storage at export.
    missing_files: list[str] = Field(default_factory=list)


class RestoreCounts(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    created: int = 0
    updated: int = 0
    skipped: int = 0


class RestoreResult(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    tables: dict[str, RestoreCounts]
    # Archive restores: stored contents (created) and existing ones (skipped).
    files: RestoreCounts | None = None
    # Print files whose content is not in storage after the restore.
    missing_files: int = 0


def export_printer(printer: Printer, credentials: bool) -> dict[str, Any]:
    data = printer.model_dump(mode="json")
    if not credentials:
        # Keep non-secret connection settings (URL, WebSocket options) only.
        data["provider_parms"] = PrinterPublic.editable_settings(printer.provider_parms)
        data["cameras"] = [
            {**camera, "password": None} for camera in data.get("cameras") or []
        ]
    return data


async def export_backup(session: AsyncSession, credentials: bool) -> Backup:
    values: dict[str, list[dict[str, Any]]] = {}
    for key, model in TABLES.items():
        query = select(model)
        if model is MaintenanceTask:
            # Asset tasks belong to asset management, not to this backup.
            query = query.where(col(MaintenanceTask.printer_id).is_not(None))
        rows = (await session.exec(query)).all()
        values[key] = [
            export_printer(row, credentials)
            if isinstance(row, Printer)
            else row.model_dump(mode="json")
            for row in rows
        ]
    return Backup(
        exported_at=get_datetime_utc(), includes_credentials=credentials, **values
    )


def upgrade_record(key: str, raw: dict[str, Any]) -> dict[str, Any]:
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


def without_auto_retry(raw: dict[str, Any]) -> dict[str, Any]:
    """Restored failed bookings are only retried by hand: the inventory may
    have received them since the backup (no automatic double booking)."""
    usage = raw.get("filament_usage")
    if not isinstance(usage, list):
        return raw
    return {
        **raw,
        "filament_usage": [
            {**entry, "auto_retry": False}
            if isinstance(entry, dict)
            and entry.get("error")
            and not entry.get("reported")
            else entry
            for entry in usage
        ],
    }


def _identity(record: Any) -> Any:
    """Primary key value(s) for `session.get` (composite keys as a tuple)."""
    names = [column.name for column in sa_inspect(type(record)).primary_key]
    if len(names) == 1:
        return getattr(record, names[0])
    return tuple(getattr(record, name) for name in names)


async def restore_backup(
    session: AsyncSession, backup: Backup, overwrite: bool
) -> RestoreResult:
    result: dict[str, RestoreCounts] = {}
    changed_printers: list[Printer] = []
    for key, model in TABLES.items():
        counts = result.setdefault(key, RestoreCounts())
        for raw in getattr(backup, key):
            raw = upgrade_record(key, raw)
            if key == "print_jobs":
                raw = without_auto_retry(raw)
            try:
                record = model.model_validate(raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"Invalid entry in {key}"
                ) from exc
            existing = await session.get(model, _identity(record))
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
                if isinstance(existing, Printer):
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


# Archive (records and file contents) ---------------------------------------

ARCHIVE_INDEX = "backup.json"
FILE_ENTRY = re.compile(r"^files/([a-z][a-z0-9-]{0,63})/([0-9a-f]{64})$")
INDEX_MAX_BYTES = 256 * 1024 * 1024


def referenced_files(backup: Backup) -> set[tuple[str, str]]:
    """(namespace, sha256) of every file content the records reference."""
    return {
        (namespace, item["sha256"])
        for namespace, items in (
            (print_files.NAMESPACE, backup.print_files),
            ("print-media", backup.print_media),
        )
        for item in items
        if isinstance(item.get("sha256"), str)
        and storage.base.SHA256.match(item["sha256"])
    }


async def missing_contents(backup: Backup) -> list[str]:
    store = storage.get_store()
    missing = []
    for namespace, sha256 in referenced_files(backup):
        if not await store.exists(storage.blob_key(namespace, sha256)):
            missing.append(sha256)
    return sorted(missing)


async def build_archive(session: AsyncSession, credentials: bool) -> Path:
    """ZIP with backup.json and the referenced contents; caller deletes it."""
    backup = await export_backup(session, credentials)
    store = storage.get_store()
    path = storage.base.get_storage_settings().staging_dir / f"{uuid.uuid4()}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    archive = zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED)
    try:
        for namespace, sha256 in sorted(referenced_files(backup)):
            key = storage.blob_key(namespace, sha256)
            if not await store.exists(key):
                backup.missing_files.append(sha256)
                continue
            with archive.open(f"files/{namespace}/{sha256}", "w") as target:
                async for chunk in store.read(key):
                    await asyncio.to_thread(target.write, chunk)
        archive.writestr(ARCHIVE_INDEX, backup.model_dump_json(indent=2))
        archive.close()
    except BaseException:
        archive.close()
        path.unlink(missing_ok=True)
        raise
    return path


async def restore_archive(
    session: AsyncSession, source: BinaryIO, overwrite: bool
) -> RestoreResult:
    limits = storage.base.get_storage_settings()
    async with storage.stage(source, limits.STORAGE_MAX_STAGED_BYTES) as staged:
        try:
            archive = zipfile.ZipFile(staged.path)
        except zipfile.BadZipFile as exc:
            raise HTTPException(status_code=422, detail="Not a ZIP archive") from exc
        with archive:
            try:
                index = archive.getinfo(ARCHIVE_INDEX)
            except KeyError as exc:
                raise HTTPException(
                    status_code=422, detail="Archive has no backup.json"
                ) from exc
            if index.file_size > INDEX_MAX_BYTES:
                raise HTTPException(status_code=413, detail="backup.json is too large")
            try:
                backup = Backup.model_validate_json(archive.read(index))
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail="Invalid backup.json"
                ) from exc
            files = await _restore_contents(archive)
    result = await restore_backup(session, backup, overwrite)
    result.files = files
    result.missing_files = len(await missing_contents(backup))
    return result


async def _restore_contents(archive: zipfile.ZipFile) -> RestoreCounts:
    """Store archived contents of known namespaces after checking their hash."""
    counts, store = RestoreCounts(), storage.get_store()
    limit = get_settings().PRINT_FILE_MAX_BYTES
    for info in archive.infolist():
        match = FILE_ENTRY.match(info.filename)
        if not match or match.group(1) not in storage.NAMESPACES:
            continue
        namespace, sha256 = match.groups()
        if await store.exists(storage.blob_key(namespace, sha256)):
            counts.skipped += 1
            continue
        with archive.open(info) as member:
            async with storage.stage(member, limit) as content:
                if content.sha256 != sha256:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Corrupt file in archive: {info.filename}",
                    )
                await storage.commit(namespace, content)
        counts.created += 1
    return counts


@router.get("/archive", response_class=FileResponse)
async def download_archive(
    session: SessionDep,
    include_credentials: Annotated[bool, Query()] = False,
) -> FileResponse:
    """ZIP with the JSON backup and print file contents."""
    path = await build_archive(session, include_credentials)
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"printers-{get_datetime_utc():%Y-%m-%d}.zip",
        content_disposition_type="attachment",
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.post("/archive/restore", response_model=RestoreResult)
async def upload_archive(
    file: UploadFile,
    session: SessionDep,
    overwrite: Annotated[bool, Query()] = False,
) -> RestoreResult:
    """Restore records and file contents from a backup archive."""
    try:
        return await restore_archive(session, file.file, overwrite)
    finally:
        await file.close()

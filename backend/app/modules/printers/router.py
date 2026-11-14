import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import history_csv, importer, service
from app.modules.printers.schemas import (
    ImportResult,
    PrinterCreate,
    PrinterPublic,
    PrintersPublic,
    PrinterUpdate,
)

router = APIRouter(
    prefix="/printers",
    tags=["printers"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/", response_model=PrintersPublic)
async def list_printers(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    group: Annotated[str | None, Query(max_length=128)] = None,
    active: bool | None = None,
) -> Any:
    """List printer inventory with editable settings, excluding credentials.

    `active` filters decommissioned (false) or active (true) printers.
    """
    return await service.list_printers(session, skip, limit, group, active)


@router.post("/import", response_model=ImportResult)
async def import_printers(
    file: UploadFile,
    session: SessionDep,
    dry_run: Annotated[bool, Query()] = True,
) -> Any:
    """Create printers from CSV (UTF-8, `,` `;` or tab separated, header row).

    Columns: name (required), provider (default moonraker), url, api_key,
    username, password, storage, provider_variant, model, group, notes,
    tool_count (alias tools, default 1).
    `ip`/`host` are accepted for url, `type` for provider. Existing names are
    skipped. dry_run (default) validates without saving.
    """
    try:
        content = await file.read(importer.MAX_BYTES + 1)
    finally:
        await file.close()
    return await domain_call(importer.import_csv(session, content, dry_run))


@router.post("/import-history", response_model=ImportResult)
async def import_history_csv(
    file: UploadFile,
    session: SessionDep,
    dry_run: Annotated[bool, Query()] = True,
) -> Any:
    """Add finished prints from CSV to recorded prints (max 1 MiB, 10000 rows).

    Columns: printer (name) or printer_id, filename and started_at (required),
    finished_at, state (completed, failed, cancelled, interrupted; default
    completed), print_hours or print_duration (seconds), filament_mm,
    material_g, material, energy_kwh, message, id. Times are ISO 8601; without
    an offset UTC is assumed. The print-jobs CSV export can be imported as is.
    Rows matching a recorded print (id, or printer, file and start within two
    minutes) are skipped. Filament is not booked to the spool inventory.
    dry_run (default) validates without saving.
    """
    try:
        content = await file.read(importer.MAX_BYTES + 1)
    finally:
        await file.close()
    return await domain_call(history_csv.import_history_csv(session, content, dry_run))


@router.post("/", response_model=PrinterPublic, status_code=201)
async def create_printer(body: PrinterCreate, session: SessionDep) -> Any:
    return await domain_call(service.create_printer(session, body))


@router.get("/{printer_id}", response_model=PrinterPublic)
async def get_printer(printer_id: uuid.UUID, session: SessionDep) -> Any:
    return await domain_call(service.get_printer(session, printer_id))


@router.put("/{printer_id}", response_model=PrinterPublic)
async def update_printer(
    printer_id: uuid.UUID, body: PrinterUpdate, session: SessionDep
) -> Any:
    """Replace manual fields with a version check; preserve detected fields.

    Omitted/null provider_parms keeps existing connection configuration.
    merge_provider_parms merges provided settings for the same provider.
    Changing provider or variant requires explicit parameters.
    """
    return await domain_call(service.update_printer(session, printer_id, body))


@router.delete("/{printer_id}", response_model=Message)
async def delete_printer(printer_id: uuid.UUID, session: SessionDep) -> Message:
    await domain_call(service.delete_printer(session, printer_id))
    return Message(message="Printer deleted")

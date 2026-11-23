"""CSV/Excel export and spreadsheet import of assets.

Exports need assets:read, imports assets:write. Registered before the main
asset router, whose `/assets/{asset_id}` would catch `/assets/export`.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from starlette.responses import Response

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.core.tabular import TABLE_RESPONSE
from app.modules.assets import register_transfer, structured, transfer
from app.modules.assets.lifecycle import AssetStatus
from app.modules.assets.schemas import (
    AssetImportInspection,
    AssetImportProfileFields,
    AssetImportProfilePublic,
    AssetImportProfilesPublic,
    AssetImportResult,
    AssetImportRunsPublic,
    AssetImportSettings,
    ExportFormat,
    StructuredImportResult,
)
from app.modules.audit.service import write_audit_log
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(require_permission("assets:read"))],
    responses={401: _error("Authentication required"), 403: _error("Access denied")},
)
Writer = Annotated[User, Depends(require_permission("assets:write"))]
Format = Annotated[ExportFormat, Query(alias="format")]
FILE_ERRORS: dict[int | str, dict[str, Any]] = {
    413: _error("File or row count too large"),
    422: _error("Unreadable file or invalid settings"),
}


@router.get(
    "/export",
    response_class=Response,
    summary="Export assets",
    responses=TABLE_RESPONSE,
)
async def export_assets(
    session: SessionDep,
    fmt: Format = "xlsx",
    q: Annotated[str | None, Query(max_length=128)] = None,
    type_id: uuid.UUID | None = None,
    status: AssetStatus | None = None,
    location_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
    manufacturer_id: uuid.UUID | None = None,
) -> Response:
    """Assets matching the list filters as CSV or Excel, with the custom fields
    of the filtered type (or of all types). The headers are the ones the
    import recognises."""
    return await transfer.export_assets(
        session,
        fmt,
        {
            "q": q,
            "type_id": type_id,
            "status": status,
            "location_id": location_id,
            "person_id": person_id,
            "manufacturer_id": manufacturer_id,
        },
    )


@router.get(
    "/export/{entity}",
    response_class=Response,
    summary="Export master data",
    responses=TABLE_RESPONSE,
)
async def export_master_data(
    entity: Literal["locations", "companies", "people"],
    session: SessionDep,
    fmt: Format = "xlsx",
) -> Response:
    """Locations, companies or people with their custom fields."""
    return await transfer.export_master_data(session, entity, fmt)


@router.post(
    "/imports/inspect",
    response_model=AssetImportInspection,
    summary="Inspect import file",
    responses=FILE_ERRORS,
)
async def inspect_import(
    file: UploadFile,
    session: SessionDep,
    _user: Writer,
    sheet: Annotated[str | None, Form(max_length=128)] = None,
    type_id: Annotated[uuid.UUID | None, Form()] = None,
) -> Any:
    """Columns, sheets and the first rows of a CSV or .xlsx file, the fields of
    the chosen asset type and a mapping guessed from the headers. Nothing is
    stored."""
    try:
        return await transfer.inspect(
            session, file.file, file.filename or "import", sheet, type_id
        )
    finally:
        await file.close()


@router.post(
    "/imports/run",
    response_model=AssetImportResult,
    summary="Import assets",
    responses=FILE_ERRORS,
)
async def run_import(
    file: UploadFile,
    session: SessionDep,
    user: Writer,
    settings: Annotated[str, Form(description="AssetImportSettings as JSON")],
) -> Any:
    """Import assets from a CSV or .xlsx file (at most 5 MiB / 5000 rows). With
    `dry_run` (default) nothing is written; the result lists what would be
    created or updated and the errors per row."""
    try:
        parsed = AssetImportSettings.model_validate_json(settings)
    except ValidationError as error:
        first = error.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        raise HTTPException(
            status_code=422, detail=f"settings.{location}: {first['msg']}"
        ) from None
    try:
        result = await transfer.run_import(
            session, file.file, file.filename or "import", parsed, user
        )
    finally:
        await file.close()
    if not parsed.dry_run:
        await write_audit_log(
            session,
            user.email,
            "assets.import",
            message=(
                f"{file.filename}: {result['created_count']} created, "
                f"{result['updated_count']} updated, {result['error_count']} errors"
            ),
        )
        await session.commit()
    return result


@router.get(
    "/imports/profiles",
    response_model=AssetImportProfilesPublic,
    summary="List import profiles",
)
async def list_import_profiles(session: SessionDep) -> Any:
    """Saved column mappings."""
    return await transfer.list_profiles(session)


@router.post(
    "/imports/profiles",
    response_model=AssetImportProfilePublic,
    status_code=201,
    summary="Create import profile",
    responses={409: _error("Name already used")},
)
async def create_import_profile(
    body: AssetImportProfileFields, session: SessionDep, _user: Writer
) -> Any:
    """Save a column mapping and options for repeated imports."""
    return await transfer.save_profile(session, None, body)


@router.put(
    "/imports/profiles/{profile_id}",
    response_model=AssetImportProfilePublic,
    summary="Update import profile",
    responses={404: _error("Not found"), 409: _error("Name already used")},
)
async def update_import_profile(
    profile_id: uuid.UUID,
    body: AssetImportProfileFields,
    session: SessionDep,
    _user: Writer,
) -> Any:
    """Replace a saved mapping."""
    return await transfer.save_profile(session, profile_id, body)


@router.delete(
    "/imports/profiles/{profile_id}",
    response_model=Message,
    summary="Delete import profile",
    responses={404: _error("Not found")},
)
async def delete_import_profile(
    profile_id: uuid.UUID, session: SessionDep, _user: Writer
) -> Message:
    """Delete a saved mapping (past runs keep their numbers)."""
    await transfer.delete_profile(session, profile_id)
    return Message(message="Import profile deleted")


@router.get(
    "/imports/runs", response_model=AssetImportRunsPublic, summary="List import runs"
)
async def list_import_runs(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> Any:
    """Recent imports and dry runs with their counts."""
    return await transfer.list_runs(session, limit)


# Types and models as YAML/JSON; master data import

Manager = Annotated[User, Depends(require_permission("assets:manage"))]
Text = Annotated[str | None, Form(max_length=1024 * 1024)]
DryRun = Annotated[bool, Form()]


async def _upload(file: UploadFile | None) -> bytes | None:
    if file is None:
        return None
    try:
        return await file.read(transfer.MAX_IMPORT_BYTES + 1)
    finally:
        await file.close()


@router.get(
    "/definitions/export",
    summary="Export asset types",
    response_class=Response,
    responses={200: {"content": {"application/yaml": {}, "application/json": {}}}},
)
async def export_definitions(
    session: SessionDep,
    fmt: Annotated[structured.DocumentFormat, Query(alias="format")] = "yaml",
) -> Response:
    """All asset types with custom fields and models as YAML or JSON, in the
    format the import reads."""
    return await structured.export_definitions(session, fmt)


@router.post(
    "/definitions/import",
    response_model=StructuredImportResult,
    summary="Import asset types",
    responses=FILE_ERRORS,
)
async def import_definitions(
    session: SessionDep,
    user: Manager,
    text: Text = None,
    file: UploadFile | None = None,
    fmt: Annotated[structured.DocumentFormat, Form(alias="format")] = "yaml",
    dry_run: DryRun = True,
) -> Any:
    """Create or extend asset types (key, name, category, fields) and their
    models (name, manufacturer, part number, defaults) from pasted text or a
    file. Matching by key / name; nothing is deleted. With `dry_run`
    (default) nothing is written."""
    content = await _upload(file)
    if content is not None:
        if len(content) > structured.MAX_TEXT_BYTES:
            raise HTTPException(status_code=413, detail="At most 1 MiB")
        text = content.decode("utf-8-sig", errors="replace")
        if (file and file.filename or "").lower().endswith(".json"):
            fmt = "json"
    if not text:
        raise HTTPException(status_code=422, detail="Paste text or choose a file")
    return await structured.import_definitions(session, text, fmt, dry_run, user)


@router.post(
    "/imports/master/{entity}",
    response_model=StructuredImportResult,
    summary="Import master data",
    responses=FILE_ERRORS,
)
async def import_master_data(
    entity: structured.MasterEntity,
    session: SessionDep,
    user: Writer,
    text: Text = None,
    file: UploadFile | None = None,
    fmt: Annotated[structured.MasterFormat, Form(alias="format")] = "csv",
    dry_run: DryRun = True,
) -> Any:
    """Create or update locations (by path, "Site / Building / Room"),
    companies (by name) or people (by email, else name) from CSV, .xlsx, YAML
    or JSON. Columns as in the export, or field keys; custom fields by label
    or key; empty cells keep stored values. With `dry_run` (default) nothing
    is written."""
    content = await _upload(file)
    if content is None and not text:
        raise HTTPException(status_code=422, detail="Paste text or choose a file")
    filename = file.filename if file else None
    return await structured.import_master_data(
        session,
        entity,
        content=content,
        filename=filename,
        text=text,
        fmt=structured.detect_format(filename, fmt),
        dry_run=dry_run,
        actor=user,
    )


# Services and consumables


@router.get(
    "/services/export",
    summary="Export services",
    response_class=Response,
    responses={200: {"content": {"application/yaml": {}, "application/json": {}}}},
)
async def export_services(
    session: SessionDep,
    fmt: Annotated[structured.DocumentFormat, Query(alias="format")] = "yaml",
) -> Response:
    """Services with their relations to other services and assets as YAML or
    JSON, in the format the import reads."""
    return await register_transfer.export_services(session, fmt)


@router.post(
    "/services/import",
    response_model=StructuredImportResult,
    summary="Import services",
    responses=FILE_ERRORS,
)
async def import_services(
    session: SessionDep,
    user: Writer,
    text: Text = None,
    file: UploadFile | None = None,
    fmt: Annotated[structured.DocumentFormat, Form(alias="format")] = "yaml",
    dry_run: DryRun = True,
) -> Any:
    """Create or update services (matched by key and environment) and add
    their relations: `depends_on: [redis]`, `runs_on: {asset: Unraid}`.
    Relations are added, never removed; duplicates are skipped, cycles
    refused. With `dry_run` (default) nothing is written."""
    content = await _upload(file)
    if content is not None:
        text = content.decode("utf-8-sig", errors="replace")
        if (file and file.filename or "").lower().endswith(".json"):
            fmt = "json"
    if not text:
        raise HTTPException(status_code=422, detail="Paste text or choose a file")
    return await register_transfer.import_services(session, text, fmt, dry_run, user)


@router.get(
    "/consumables/export",
    summary="Export consumables",
    response_class=Response,
    responses=TABLE_RESPONSE,
)
async def export_consumables(session: SessionDep, fmt: Format = "xlsx") -> Response:
    """Consumables with one `Stock: <location>` column per stocked location."""
    return await register_transfer.export_consumables(session, fmt)


@router.post(
    "/consumables/import",
    response_model=StructuredImportResult,
    summary="Import consumables",
    responses=FILE_ERRORS,
)
async def import_consumables(
    session: SessionDep,
    user: Writer,
    text: Text = None,
    file: UploadFile | None = None,
    fmt: Annotated[structured.MasterFormat, Form(alias="format")] = "csv",
    dry_run: DryRun = True,
) -> Any:
    """Create or update consumables (by part number, else name) from CSV,
    .xlsx, YAML or JSON. `Stock: <location path>` columns (YAML:
    `stock: {Office: 5}`) set the counted stock with an inventory booking.
    With `dry_run` (default) nothing is written."""
    content = await _upload(file)
    if content is None and not text:
        raise HTTPException(status_code=422, detail="Paste text or choose a file")
    filename = file.filename if file else None
    return await register_transfer.import_consumables(
        session,
        content=content,
        filename=filename,
        text=text,
        fmt=structured.detect_format(filename, fmt),
        dry_run=dry_run,
        actor=user,
    )

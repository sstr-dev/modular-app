"""Filament profiles as NFC tag data: formats, preview, download, dump reading.

The formats themselves live in `nfc.formats` (OpenPrintTag, OpenSpool, ...);
writing over an agent's reader is in `nfc.readers`.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse
from app.modules.printers.models import FilamentProfile
from app.modules.printers.nfc import ndef
from app.modules.printers.nfc.formats import (
    FORMATS,
    TagFormat,
    TagFormatInfo,
    TagFormatKey,
    TagPreview,
    TagReading,
    file_name,
    read_memory,
)
from app.modules.rbac.dependencies import require_permission

MAX_DUMP_BYTES = 16 * 1024
Capacity = Annotated[
    int | None,
    Query(
        ge=64,
        le=2040,
        multiple_of=8,
        description="Bytes the tag image may use (default: the format's default "
        "tag, e.g. 312 for ICODE SLIX2 or 496 for NTAG215)",
    ),
]

router = APIRouter(
    prefix="/filament-profiles",
    tags=["filaments"],
    dependencies=[Depends(require_permission("printers:read"))],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)


async def _profile(session: SessionDep, profile_id: uuid.UUID) -> FilamentProfile:
    item = await session.get(FilamentProfile, profile_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Filament profile not found")
    return item


ProfileDep = Annotated[FilamentProfile, Depends(_profile)]


def _profile_format(key: TagFormatKey) -> TagFormat:
    """A format a profile can be written as (FilaMan tags name a spool)."""
    item = FORMATS.get(key)
    if item is None:
        raise DomainError(
            status_code=422,
            detail="FilaMan tags name a spool; write them from the spool list",
        )
    return item


@router.get("/tag-formats", response_model=list[TagFormatInfo])
async def list_tag_formats() -> list[TagFormatInfo]:
    """Tag formats a profile can be written as, with typical tag sizes."""
    return [item.info() for item in FORMATS.values()]


@router.get("/{profile_id}/tags/{tag_format}", response_model=TagPreview)
async def preview_tag(
    profile: ProfileDep, tag_format: TagFormatKey, capacity: Capacity = None
) -> TagPreview:
    """Fields of the profile in a tag format and whether they fit the tag."""
    item = _profile_format(tag_format)
    return item.preview(profile, capacity or item.default_capacity)


@router.get(
    "/{profile_id}/tags/{tag_format}/download",
    response_class=Response,
    responses={
        200: {"content": {"application/octet-stream": {}, "application/json": {}}}
    },
)
async def download_tag(
    profile: ProfileDep, tag_format: TagFormatKey, capacity: Capacity = None
) -> Response:
    """Tag image (OpenPrintTag: from the CC) or record payload (OpenSpool JSON)
    for NFC writing tools."""
    item = _profile_format(tag_format)
    content = item.download(profile, capacity or item.default_capacity)
    name = f"{file_name(profile)}.{item.download_extension}"
    return Response(
        content,
        media_type=item.download_media_type,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/tags/read", response_model=TagReading)
async def read_tag_dump(
    session: SessionDep, file: Annotated[UploadFile, File()]
) -> TagReading:
    """Read a tag dump (binary, hex or Flipper NFC file) in any known format."""
    content = await file.read(MAX_DUMP_BYTES + 1)
    if len(content) > MAX_DUMP_BYTES:
        raise HTTPException(status_code=413, detail="Dump is too large")
    return await read_memory(session, ndef.parse_dump(content))

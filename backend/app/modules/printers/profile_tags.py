"""Filament profiles as OpenPrintTag NFC data (stage 1: files, no reader).

A profile maps to the standard main-section fields; the specification forbids
custom keys there, so tags are matched to profiles by their material UUID
(derived from brand and material name, as the specification defines). Tag
images can be downloaded for NFC writing tools and uploaded dumps are read.
"""

import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import ConfigDict, JsonValue
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Schema
from app.modules.printers import openprinttag as opt
from app.modules.printers.models import FilamentProfile
from app.modules.printers.openprinttag_spec import ENUMS
from app.modules.printers.profiles import list_profiles
from app.modules.rbac.dependencies import require_permission

MAX_DUMP_BYTES = 16 * 1024
Capacity = Annotated[
    int,
    Query(
        ge=64,
        le=2040,
        multiple_of=8,
        description="Usable tag bytes incl. capability container (ICODE SLIX2: 312)",
    ),
]
# Profile fields mapped 1:1 to main-section fields.
PLAIN = {
    "density": "density",
    "diameter_mm": "filament_diameter",
    "nozzle_temp_min": "min_print_temperature",
    "nozzle_temp_max": "max_print_temperature",
    "bed_temp_min": "min_bed_temperature",
    "bed_temp_max": "max_bed_temperature",
    "chamber_temp": "chamber_temperature",
    "drying_temp": "drying_temperature",
    "filament_weight_g": "nominal_netto_full_weight",
    "spool_weight_g": "empty_container_weight",
    "sku": "brand_specific_package_id",
}
# Shown as missing when empty; printers use them for checks and presets.
RECOMMENDED = (
    "manufacturer",
    "color_hex",
    "density",
    "nozzle_temp_min",
    "nozzle_temp_max",
    "bed_temp_min",
    "bed_temp_max",
    "filament_weight_g",
    "spool_weight_g",
)


def material_type(material: str) -> str | None:
    """Specification abbreviation of a library material, e.g. 'PLA+' -> 'PLA'."""
    known = {name.lower(): name for name in ENUMS["material_type"].values()}
    if material.lower() in known:
        return known[material.lower()]
    for token in re.findall(r"[A-Za-z0-9]+", material):
        if token.lower() in known:
            return known[token.lower()]
    return None


def material_name(profile: FilamentProfile) -> str:
    """Product name incl. color, like manufacturers write it ('PLA ... Black')."""
    name = profile.name
    if profile.color_name and profile.color_name.lower() not in name.lower():
        name = f"{name} {profile.color_name}"
    return name.encode()[:63].decode(errors="ignore").strip()


def profile_main(profile: FilamentProfile) -> dict[str, Any]:
    main: dict[str, Any] = {
        "material_class": "FFF",
        "material_type": material_type(profile.material),
        "material_name": material_name(profile),
        "brand_name": (profile.manufacturer or "").encode()[:31].decode(errors="ignore")
        or None,
        "primary_color": profile.color_hex,
        "drying_time": round(profile.drying_hours * 60)
        if profile.drying_hours is not None
        else None,
    }
    for field, target in PLAIN.items():
        value = getattr(profile, field)
        if field == "sku" and value:
            value = str(value).encode()[:16].decode(errors="ignore")
        main[target] = value
    return {key: value for key, value in main.items() if value is not None}


def main_to_profile(main: dict[str, Any]) -> dict[str, Any]:
    """Profile values suggested by a tag's main section."""
    values: dict[str, Any] = {
        "name": main.get("material_name") or "Unnamed filament",
        "manufacturer": main.get("brand_name"),
        "material": main.get("material_type")
        if isinstance(main.get("material_type"), str)
        else "Other",
        "color_hex": (main.get("primary_color") or "")[:7] or None,
        "diameter_mm": main.get("filament_diameter") or 1.75,
    }
    for field, source in PLAIN.items():
        if field != "diameter_mm" and main.get(source) is not None:
            values[field] = main[source]
    if isinstance(main.get("drying_time"), int | float):
        values["drying_hours"] = round(main["drying_time"] / 60, 2)
    return values


def profile_uuid(profile: FilamentProfile) -> str | None:
    return opt.uuids(profile_main(profile)).get("material_uuid")


class TagPreview(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    capacity: int
    main: dict[str, JsonValue]
    # Bytes used by the main section and available in its region.
    main_bytes: int
    main_room: int
    material_uuid: str | None = None
    missing: list[str]


class TagRegion(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    offset: int
    size: int
    used: int


class TagReading(Schema):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    capacity: int
    regions: dict[str, TagRegion]
    main: dict[str, JsonValue]
    aux: dict[str, JsonValue] | None = None
    # Keys the specification does not define, per section (hex for bytes).
    unknown: dict[str, dict[str, JsonValue]]
    uris: list[str]
    uuids: dict[str, str]
    remaining_weight_g: float | None = None
    # Profile with the same material UUID (or brand and name).
    profile_id: uuid.UUID | None = None
    suggested_profile: dict[str, JsonValue]


def _json(value: Any) -> JsonValue:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_json(item) for item in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def preview(profile: FilamentProfile, capacity: int) -> TagPreview:
    main = profile_main(profile)
    image = opt.encode(main, capacity=capacity)
    content = opt.decode(image)
    region = content.regions["main"]
    return TagPreview(
        capacity=capacity,
        main={key: _json(value) for key, value in content.main.values.items()},
        main_bytes=region.used,
        main_room=region.size,
        material_uuid=opt.uuids(content.main.values).get("material_uuid"),
        missing=[name for name in RECOMMENDED if getattr(profile, name) is None],
    )


async def read_dump(session: AsyncSession, content: bytes) -> TagReading:
    tag = opt.decode(opt.parse_dump(content))
    main = tag.main.values
    ids = opt.uuids(main)
    remaining = None
    if tag.aux is not None and isinstance(
        tag.aux.values.get("consumed_weight"), int | float
    ):
        full = main.get("actual_netto_full_weight") or main.get(
            "nominal_netto_full_weight"
        )
        if isinstance(full, int | float):
            remaining = round(max(0.0, full - tag.aux.values["consumed_weight"]), 1)
    match = None
    profiles = (await list_profiles(session)).profiles
    rows = [await session.get(FilamentProfile, item.id) for item in profiles]
    candidates = [row for row in rows if row is not None]
    wanted = ids.get("material_uuid")
    for row in candidates:
        if wanted and profile_uuid(row) == wanted:
            match = row.id
            break
    if match is None and main.get("material_name"):
        for row in candidates:
            if (row.manufacturer or "").lower() == str(
                main.get("brand_name") or ""
            ).lower() and material_name(row).lower() == str(
                main["material_name"]
            ).lower():
                match = row.id
                break
    sections = {"main": tag.main, "aux": tag.aux, "meta": tag.meta}
    return TagReading(
        capacity=tag.capacity,
        regions={
            name: TagRegion(offset=item.offset, size=item.size, used=item.used)
            for name, item in tag.regions.items()
        },
        main={key: _json(value) for key, value in main.items()},
        aux=(
            {key: _json(value) for key, value in tag.aux.values.items()}
            if tag.aux is not None
            else None
        ),
        unknown={
            name: {str(key): _json(value) for key, value in section.unknown.items()}
            for name, section in sections.items()
            if section is not None and section.unknown
        },
        uris=tag.uris,
        uuids=ids,
        remaining_weight_g=remaining,
        profile_id=match,
        suggested_profile={
            key: _json(value) for key, value in main_to_profile(main).items()
        },
    )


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


async def _profile(session: AsyncSession, profile_id: uuid.UUID) -> FilamentProfile:
    item = await session.get(FilamentProfile, profile_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Filament profile not found")
    return item


def _http(exc: DomainError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/{profile_id}/openprinttag", response_model=TagPreview)
async def preview_openprinttag(
    profile_id: uuid.UUID,
    session: SessionDep,
    capacity: Capacity = opt.DEFAULT_CAPACITY,
) -> TagPreview:
    """OpenPrintTag fields of a profile and whether they fit the tag."""
    try:
        return preview(await _profile(session, profile_id), capacity)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get(
    "/{profile_id}/openprinttag.bin",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download_openprinttag(
    profile_id: uuid.UUID,
    session: SessionDep,
    capacity: Capacity = opt.DEFAULT_CAPACITY,
) -> Response:
    """Tag image (from the capability container) for NFC writing tools."""
    profile = await _profile(session, profile_id)
    try:
        image = opt.encode(profile_main(profile), capacity=capacity)
    except DomainError as exc:
        raise _http(exc) from exc
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", material_name(profile)).strip("-")
    return Response(
        image,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{name or "filament"}.bin"'
        },
    )


@router.post("/openprinttag/read", response_model=TagReading)
async def read_openprinttag(
    session: SessionDep, file: Annotated[UploadFile, File()]
) -> TagReading:
    """Read an OpenPrintTag dump (binary, hex or Flipper NFC file)."""
    content = await file.read(MAX_DUMP_BYTES + 1)
    if len(content) > MAX_DUMP_BYTES:
        raise HTTPException(status_code=413, detail="Dump is too large")
    try:
        return await read_dump(session, content)
    except DomainError as exc:
        raise _http(exc) from exc

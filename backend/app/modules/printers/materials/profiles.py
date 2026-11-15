"""Filament profiles: print settings per filament product.

Without a spool inventory, profiles are local. With FilaMan or Spoolman
configured, that inventory leads: `sync` caches its filaments as profiles, and
changes to fields it stores (`synced_fields`) are written there first. Fields
it does not store (e.g. drying or pressure advance with Spoolman) are kept
locally and survive syncs. Profiles feed tags and slicer presets later.
"""

import uuid
from datetime import datetime
from typing import Any, Self

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field, computed_field, field_validator, model_validator
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Schema
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import inventory
from app.modules.printers.inventory import LOCAL, PROVIDERS
from app.modules.printers.inventory.base import LABELS, display_name
from app.modules.printers.materials.colors import color_hex
from app.modules.printers.models import FilamentProfile, LocalSpool
from app.modules.rbac.dependencies import require_permission

DEFAULT_MATERIAL = "Other"


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ProfileValues(Schema):
    """Editable profile fields; null means unknown."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=128)
    manufacturer: str | None = Field(default=None, max_length=128)
    material: str = Field(min_length=1, max_length=64)
    color_name: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, max_length=7)
    sku: str | None = Field(default=None, max_length=128)
    diameter_mm: float = Field(default=1.75, gt=0, le=5)
    density: float | None = Field(default=None, gt=0, le=20)
    nozzle_temp_min: float | None = Field(default=None, ge=0, le=600)
    nozzle_temp_max: float | None = Field(default=None, ge=0, le=600)
    bed_temp_min: float | None = Field(default=None, ge=0, le=200)
    bed_temp_max: float | None = Field(default=None, ge=0, le=200)
    chamber_temp: float | None = Field(default=None, ge=0, le=200)
    fan_min_percent: float | None = Field(default=None, ge=0, le=100)
    fan_max_percent: float | None = Field(default=None, ge=0, le=100)
    drying_temp: float | None = Field(default=None, ge=0, le=200)
    drying_hours: float | None = Field(default=None, ge=0, le=200)
    max_volumetric_speed: float | None = Field(default=None, gt=0, le=200)
    flow_ratio: float | None = Field(default=None, gt=0, le=3)
    pressure_advance: float | None = Field(default=None, ge=0, le=5)
    filament_weight_g: float | None = Field(default=None, gt=0, le=100_000)
    spool_weight_g: float | None = Field(default=None, ge=0, le=100_000)
    price_per_kg: float | None = Field(default=None, ge=0, le=100_000)
    notes: str = Field(default="", max_length=4000)

    @field_validator("name", "material")
    @classmethod
    def _required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()

    @field_validator("manufacturer", "color_name", "sku")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _clean(value)

    @field_validator("color_hex")
    @classmethod
    def _hex(cls, value: str | None) -> str | None:
        if not _clean(value):
            return None
        normalized = color_hex(value)
        if normalized is None:
            raise ValueError("use a hex color like #F7B30F")
        return normalized

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        for low, high in RANGES:
            low_value, high_value = getattr(self, low), getattr(self, high)
            if low_value is not None and high_value is not None:
                if low_value > high_value:
                    raise ValueError(f"{low} must not exceed {high}")
        return self


RANGES = (
    ("nozzle_temp_min", "nozzle_temp_max"),
    ("bed_temp_min", "bed_temp_max"),
    ("fan_min_percent", "fan_max_percent"),
)
FIELDS = tuple(ProfileValues.model_fields)


class ProfileUpdate(Schema):
    """Changed fields only; omitted fields stay as they are."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str | None = Field(default=None, min_length=1, max_length=128)
    manufacturer: str | None = Field(default=None, max_length=128)
    material: str | None = Field(default=None, min_length=1, max_length=64)
    color_name: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, max_length=7)
    sku: str | None = Field(default=None, max_length=128)
    diameter_mm: float | None = Field(default=None, gt=0, le=5)
    density: float | None = Field(default=None, gt=0, le=20)
    nozzle_temp_min: float | None = Field(default=None, ge=0, le=600)
    nozzle_temp_max: float | None = Field(default=None, ge=0, le=600)
    bed_temp_min: float | None = Field(default=None, ge=0, le=200)
    bed_temp_max: float | None = Field(default=None, ge=0, le=200)
    chamber_temp: float | None = Field(default=None, ge=0, le=200)
    fan_min_percent: float | None = Field(default=None, ge=0, le=100)
    fan_max_percent: float | None = Field(default=None, ge=0, le=100)
    drying_temp: float | None = Field(default=None, ge=0, le=200)
    drying_hours: float | None = Field(default=None, ge=0, le=200)
    max_volumetric_speed: float | None = Field(default=None, gt=0, le=200)
    flow_ratio: float | None = Field(default=None, gt=0, le=3)
    pressure_advance: float | None = Field(default=None, ge=0, le=5)
    filament_weight_g: float | None = Field(default=None, gt=0, le=100_000)
    spool_weight_g: float | None = Field(default=None, ge=0, le=100_000)
    price_per_kg: float | None = Field(default=None, ge=0, le=100_000)
    notes: str | None = Field(default=None, max_length=4000)


class FilamentProfilePublic(ProfileValues):
    model_config = ConfigDict(from_attributes=True, extra="ignore")
    id: uuid.UUID
    provider: str | None = None
    external_id: str | None = None
    updated_at: datetime
    synced_at: datetime | None = None
    # Stored in the provider (overwritten by sync) and not editable here.
    synced_fields: list[str] = []
    locked_fields: list[str] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def title(self) -> str:
        """Display name: manufacturer, material, name and color name."""
        name = self.name
        if self.color_name and self.color_name.lower() not in name.lower():
            name = f"{name} {self.color_name}"
        return display_name(self.manufacturer, self.material, name)


class ProfileList(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    provider: str | None = None
    label: str | None = None
    profiles: list[FilamentProfilePublic]


class SyncResult(Schema):
    model_config = STRICT_RESPONSE_SCHEMA
    created: int
    updated: int
    removed: int


async def profile_for_filament(
    session: AsyncSession, provider: str | None, filament_id: str | None
) -> FilamentProfile | None:
    """Synced profile of an inventory filament (e.g. a spool's filament).

    Local spools refer to their profile directly (`filament_id` = profile id).
    """
    if not provider or not filament_id:
        return None
    if provider == LOCAL:
        try:
            return await session.get(FilamentProfile, uuid.UUID(filament_id))
        except ValueError:
            return None
    return (
        await session.exec(
            select(FilamentProfile).where(
                FilamentProfile.provider == provider,
                FilamentProfile.external_id == filament_id,
            )
        )
    ).first()


async def link_spools(
    session: AsyncSession, provider: str | None, spools: list[Any]
) -> list[Any]:
    """Set `profile_id` on inventory spools from synced profiles."""
    if not provider or provider == LOCAL:
        return spools  # local spools carry their profile id
    ids = {
        row.external_id: row.id
        for row in (
            await session.exec(
                select(FilamentProfile).where(FilamentProfile.provider == provider)
            )
        ).all()
    }
    for spool in spools:
        spool.profile_id = ids.get(spool.filament_id)
    return spools


def values_of(item: FilamentProfile) -> dict[str, Any]:
    return {name: getattr(item, name) for name in FIELDS}


def _validated(values: dict[str, Any]) -> dict[str, Any]:
    try:
        return ProfileValues.model_validate(values).model_dump()
    except ValueError as exc:
        raise DomainError(status_code=422, detail=_message(exc)) from None


def _message(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'profile'}: "
            f"{error['msg']}"
            for error in errors()
        )
    return str(exc)


def public(item: FilamentProfile) -> FilamentProfilePublic:
    module = PROVIDERS.get(item.provider or "")
    data = FilamentProfilePublic.model_validate(item)
    if module is not None:
        data.synced_fields = sorted(module.PROFILE_FIELDS)
        data.locked_fields = sorted(module.PROFILE_LOCKED)
    return data


async def list_profiles(session: AsyncSession) -> ProfileList:
    provider = await inventory.active()
    rows = (
        await session.exec(
            select(FilamentProfile).order_by(
                col(FilamentProfile.material),
                col(FilamentProfile.manufacturer),
                col(FilamentProfile.name),
            )
        )
    ).all()
    # Profiles of a provider that is no longer configured are hidden.
    shown = [row for row in rows if row.provider in (None, provider)]
    return ProfileList(
        provider=provider,
        label=LABELS.get(provider or ""),
        profiles=[public(row) for row in shown],
    )


async def create_profile(session: AsyncSession, body: ProfileValues) -> FilamentProfile:
    provider = await inventory.active()
    if provider is not None:
        raise DomainError(
            status_code=409,
            detail=f"{LABELS[provider]} leads the filament catalog: create the "
            "filament there, then sync",
        )
    item = FilamentProfile(**body.model_dump())
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def update_profile(
    session: AsyncSession, item: FilamentProfile, changes: dict[str, Any]
) -> FilamentProfile:
    unknown = sorted(set(changes) - set(FIELDS))
    if unknown:
        raise DomainError(
            status_code=422, detail=f"Unknown profile fields: {', '.join(unknown)}"
        )
    current = values_of(item)
    merged = _validated({**current, **changes})
    changed = {name: merged[name] for name in changes if merged[name] != current[name]}
    if item.provider is not None and changed:
        if item.provider != await inventory.active():
            raise DomainError(
                status_code=409,
                detail=f"{LABELS.get(item.provider, item.provider)} is not configured",
            )
        module = PROVIDERS[item.provider]
        locked = sorted(set(changed) & module.PROFILE_LOCKED)
        if locked:
            raise DomainError(
                status_code=422,
                detail=f"Change {', '.join(locked)} in {LABELS[item.provider]}",
            )
        remote = {
            name: value
            for name, value in changed.items()
            if name in module.PROFILE_FIELDS
        }
        if remote:
            assert item.external_id is not None
            await module.update_profile(item.external_id, remote, merged)
    for name, value in changed.items():
        setattr(item, name, value)
    if changed:
        item.updated_at = get_datetime_utc()
        session.add(item)
        await commit(session)
        await session.refresh(item)
    return item


async def delete_profile(session: AsyncSession, item: FilamentProfile) -> None:
    if item.provider is not None:
        raise DomainError(
            status_code=409,
            detail=f"Delete the filament in {LABELS.get(item.provider, item.provider)}"
            ", then sync",
        )
    spools = (
        await session.exec(select(func.count()).where(LocalSpool.profile_id == item.id))
    ).one()
    if spools:
        raise DomainError(
            status_code=409,
            detail=f"{spools} local spool(s) use this profile: change or delete "
            "them first",
        )
    await session.delete(item)
    await commit(session)


async def sync_profiles(session: AsyncSession) -> SyncResult:
    """Cache the active inventory's filaments; keeps local-only fields."""
    name = await inventory.active()
    if name is None:
        raise DomainError(status_code=409, detail="No spool inventory is configured")
    module = PROVIDERS[name]
    remote = await module.profiles()
    existing = {
        row.external_id: row
        for row in (
            await session.exec(
                select(FilamentProfile).where(FilamentProfile.provider == name)
            )
        ).all()
    }
    result = SyncResult(created=0, updated=0, removed=0)
    now = get_datetime_utc()
    seen: set[str] = set()
    for external_id, raw in remote:
        if external_id in seen:
            continue
        seen.add(external_id)
        row = existing.get(external_id)
        incoming = {key: raw.get(key) for key in module.PROFILE_FIELDS}
        # Local-only fields (e.g. notes from a custom field) only fill gaps.
        local_fill = {
            key: value
            for key, value in raw.items()
            if key not in module.PROFILE_FIELDS
            and key in FIELDS
            and value not in (None, "")
            and not (row and getattr(row, key))
        }
        incoming["name"] = incoming.get("name") or f"Filament {external_id}"
        incoming["material"] = incoming.get("material") or DEFAULT_MATERIAL
        if not incoming.get("diameter_mm"):
            incoming["diameter_mm"] = 1.75
        base = (
            values_of(row)
            if row
            else ProfileValues(
                name=incoming["name"], material=incoming["material"]
            ).model_dump()
        )
        try:
            values = ProfileValues.model_validate(
                {**base, **local_fill, **incoming}
            ).model_dump()
        except ValueError:
            # Keep provider values that validate on their own.
            values = dict(base)
            for key, value in {**local_fill, **incoming}.items():
                try:
                    values = ProfileValues.model_validate(
                        {**values, key: value}
                    ).model_dump()
                except ValueError:
                    continue
        if row is None:
            row = FilamentProfile(provider=name, external_id=external_id, **values)
            result.created += 1
        else:
            if values != values_of(row):
                result.updated += 1
                row.updated_at = now
            for key, value in values.items():
                setattr(row, key, value)
        row.synced_at = now
        session.add(row)
    for external_id, row in existing.items():
        if external_id not in seen:
            await session.delete(row)
            result.removed += 1
    await commit(session)
    return result


router = APIRouter(
    prefix="/filament-profiles",
    tags=["filaments"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)
admin = [Depends(get_current_active_superuser)]


async def _get(session: AsyncSession, profile_id: uuid.UUID) -> FilamentProfile:
    item = await session.get(FilamentProfile, profile_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Filament profile not found")
    return item


@router.get(
    "",
    response_model=ProfileList,
    dependencies=[Depends(require_permission("printers:read"))],
)
async def read_filament_profiles(session: SessionDep) -> ProfileList:
    """Local profiles, or the configured inventory's synced filaments."""
    return await list_profiles(session)


@router.post(
    "", response_model=FilamentProfilePublic, status_code=201, dependencies=admin
)
async def create_filament_profile(
    body: ProfileValues, session: SessionDep
) -> FilamentProfilePublic:
    """Create a local profile (only without a spool inventory)."""
    return public(await create_profile(session, body))


@router.patch("/{profile_id}", response_model=FilamentProfilePublic, dependencies=admin)
async def update_filament_profile(
    profile_id: uuid.UUID, body: ProfileUpdate, session: SessionDep
) -> FilamentProfilePublic:
    """Change fields; inventory fields are written to the inventory first."""
    item = await _get(session, profile_id)
    changes = body.model_dump(include=body.model_fields_set)
    if "notes" in changes and changes["notes"] is None:
        changes["notes"] = ""
    return public(await update_profile(session, item, changes))


@router.delete("/{profile_id}", status_code=204, dependencies=admin)
async def delete_filament_profile(profile_id: uuid.UUID, session: SessionDep) -> None:
    await delete_profile(session, await _get(session, profile_id))


@router.post("/sync", response_model=SyncResult, dependencies=admin)
async def sync_filament_profiles(session: SessionDep) -> SyncResult:
    """Fetch the inventory's filaments into profiles."""
    result: SyncResult = await sync_profiles(session)
    return result

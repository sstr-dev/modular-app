"""Built-in spool inventory, active while neither FilaMan nor Spoolman is set.

A configured external inventory always wins (see `inventory.mode`); this one
only keeps the minimum for the app's own workflows: spools with a filament
profile, remaining and tare weight, location, usage and weighing. There is no
synchronisation and no catalogue of its own: filament data comes from the
local filament profiles.
"""

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.printers.inventory.base import (
    SPOOL_STATUSES,
    UNUSED_STATUSES,
    InventoryFilament,
    Spool,
    SpoolStatus,
    grams,
)
from app.modules.printers.materials.colors import color_hex
from app.modules.printers.models import FilamentProfile, LocalSpool

type SpoolStatusKey = Literal["new", "opened", "drying", "active", "empty", "archived"]
NAME = "local"
LABEL = "Local inventory"


class LocalSpoolValues(BaseModel):
    """Editable fields; empty descriptive fields inherit from the profile."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    profile_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=128)
    vendor: str | None = Field(default=None, max_length=128)
    material: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, max_length=7)
    initial_weight: float | None = Field(default=None, ge=0, le=100_000)
    remaining_weight: float | None = Field(default=None, ge=0, le=100_000)
    spool_weight: float | None = Field(default=None, ge=0, le=10_000)
    diameter_mm: float | None = Field(default=None, gt=0, le=10)
    density: float | None = Field(default=None, gt=0, le=30)
    location: str | None = Field(default=None, max_length=128)
    price: float | None = Field(default=None, ge=0, le=100_000)
    status: SpoolStatusKey = "new"
    notes: str = Field(default="", max_length=4000)

    @field_validator("name", "vendor", "material", "location", mode="after")
    @classmethod
    def _empty_none(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("color_hex", mode="before")
    @classmethod
    def _color(cls, value: Any) -> str | None:
        if value in (None, ""):
            return None
        hex_value = color_hex(value)
        if hex_value is None:
            raise ValueError("Use a color like #1a2b3c")
        return hex_value


class LocalSpoolPublic(Spool):
    """A local spool as listed (`Spool`) plus its own stored values."""

    stored: LocalSpoolValues


def _pick(own: Any, inherited: Any) -> Any:
    return own if own not in (None, "") else inherited


def to_spool(row: LocalSpool, profile: FilamentProfile | None) -> Spool:
    """Effective spool: own values, gaps filled from the profile."""
    p = profile
    material = _pick(row.material, p.material if p else None)
    initial = _pick(row.initial_weight, p.filament_weight_g if p else None)
    return Spool(
        id=row.id or 0,
        filament_id=str(row.profile_id) if row.profile_id else None,
        profile_id=row.profile_id,
        name=_pick(row.name, p.name if p else None) or material or f"Spool {row.id}",
        vendor=_pick(row.vendor, p.manufacturer if p else None),
        material=material,
        color_hex=_pick(row.color_hex, p.color_hex if p else None),
        remaining_weight=row.remaining_weight
        if row.remaining_weight is not None
        else initial,
        initial_weight=initial,
        spool_weight=_pick(row.spool_weight, p.spool_weight_g if p else None),
        location=row.location,
        diameter_mm=_pick(row.diameter_mm, p.diameter_mm if p else None),
        density=_pick(row.density, p.density if p else None),
        price=row.price,
        status=row.status,
        status_label=SPOOL_STATUSES.get(row.status, row.status),
    )


def public(row: LocalSpool, profile: FilamentProfile | None) -> LocalSpoolPublic:
    return LocalSpoolPublic(
        **to_spool(row, profile).model_dump(),
        stored=LocalSpoolValues.model_validate(row, from_attributes=True),
    )


async def _profile(
    session: AsyncSession, profile_id: uuid.UUID | None
) -> FilamentProfile | None:
    return await session.get(FilamentProfile, profile_id) if profile_id else None


async def _row(session: AsyncSession, spool_id: int) -> LocalSpool:
    row = await session.get(LocalSpool, spool_id)
    if row is None:
        raise DomainError(status_code=404, detail="Spool not found")
    return row


async def list_rows(
    session: AsyncSession, archived: bool = False
) -> list[tuple[LocalSpool, FilamentProfile | None]]:
    query = select(LocalSpool).order_by(col(LocalSpool.id))
    if not archived:
        query = query.where(LocalSpool.status != "archived")
    rows = (await session.exec(query)).all()
    ids = {row.profile_id for row in rows if row.profile_id}
    profiles = (
        {
            item.id: item
            for item in (
                await session.exec(
                    select(FilamentProfile).where(col(FilamentProfile.id).in_(ids))
                )
            ).all()
        }
        if ids
        else {}
    )
    return [(row, profiles.get(row.profile_id)) for row in rows]  # type: ignore[arg-type]


async def save(
    session: AsyncSession, values: LocalSpoolValues, row: LocalSpool | None = None
) -> LocalSpool:
    """Create or update a spool; the caller commits."""
    profile = await _profile(session, values.profile_id)
    if values.profile_id and profile is None:
        raise DomainError(status_code=404, detail="Filament profile not found")
    if row is None:
        row = LocalSpool()
        # A new spool starts full unless a remaining weight is given.
        if values.remaining_weight is None:
            values.remaining_weight = _pick(
                values.initial_weight, profile.filament_weight_g if profile else None
            )
    for name, value in values.model_dump().items():
        setattr(row, name, value)
    row.updated_at = get_datetime_utc()
    session.add(row)
    await session.flush()
    return row


def _follow_weight(row: LocalSpool) -> None:
    """A booked print puts a new/opened/drying spool in use; 0 g is empty."""
    if row.remaining_weight == 0:
        row.status = "empty"
    elif row.status in UNUSED_STATUSES:
        row.status = "active"


class LocalInventory:
    """Same interface as the `spoolman`/`filaman` modules, bound to a session.

    Writes are flushed, not committed: they belong to the caller's transaction.
    """

    PROFILE_FIELDS: frozenset[str] = frozenset()
    PROFILE_LOCKED: frozenset[str] = frozenset()

    def __init__(self, session: AsyncSession):
        self.session = session

    async def version(self) -> str | None:
        return None

    async def list_spools(self) -> list[Spool]:
        return [to_spool(row, p) for row, p in await list_rows(self.session)]

    async def get_spool(self, spool_id: int) -> Spool:
        row = await _row(self.session, spool_id)
        return to_spool(row, await _profile(self.session, row.profile_id))

    async def filaments(self) -> list[InventoryFilament]:
        return []  # the filament profiles are the catalogue

    async def statuses(self) -> list[SpoolStatus]:
        return [SpoolStatus(key=k, label=v) for k, v in SPOOL_STATUSES.items()]

    async def set_status(self, spool_id: int, status: str, note: str) -> None:
        del note
        row = await _row(self.session, spool_id)
        row.status = status
        row.updated_at = get_datetime_utc()
        self.session.add(row)
        await self.session.flush()

    async def booked(self, spool_id: int, marker: str) -> bool:
        """Local bookings commit with the print's usage: a failed one never
        changed the spool."""
        del spool_id, marker
        return False

    async def use(
        self, spool_id: int, used_mm: float | None, used_g: float | None, note: str
    ) -> None:
        del note
        row = await _row(self.session, spool_id)
        spool = to_spool(row, await _profile(self.session, row.profile_id))
        weight = used_g or (
            grams(used_mm, spool.diameter_mm, spool.density) if used_mm else None
        )
        if weight is None:
            raise DomainError(
                status_code=422,
                detail="Set diameter and density (spool or profile) to book lengths",
            )
        if spool.remaining_weight is None:
            raise DomainError(
                status_code=422, detail="The spool has no remaining weight"
            )
        row.remaining_weight = round(max(0.0, spool.remaining_weight - weight), 2)
        _follow_weight(row)
        row.updated_at = get_datetime_utc()
        self.session.add(row)
        await self.session.flush()

    async def measure(self, spool_id: int, gross_g: float, note: str) -> None:
        del note
        row = await _row(self.session, spool_id)
        spool = to_spool(row, await _profile(self.session, row.profile_id))
        if spool.spool_weight is None:
            raise DomainError(status_code=422, detail="Set the empty spool weight")
        row.remaining_weight = round(max(0.0, gross_g - spool.spool_weight), 1)
        if row.remaining_weight == 0:
            row.status = "empty"
        row.updated_at = get_datetime_utc()
        self.session.add(row)
        await self.session.flush()

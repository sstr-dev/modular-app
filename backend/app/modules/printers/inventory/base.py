"""Provider-neutral spool inventory types and HTTP helper."""

import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx2 as httpx
from pydantic import BaseModel, computed_field

from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA

type ProviderName = Literal["spoolman", "filaman", "local"]
LABELS: dict[str, str] = {
    "spoolman": "Spoolman",
    "filaman": "FilaMan",
    "local": "Local inventory",
}


# Spool life cycle as in FilaMan (also used by the local inventory).
SPOOL_STATUSES: dict[str, str] = {
    "new": "New",
    "opened": "Opened",
    "drying": "Drying",
    "active": "Active",
    "empty": "Empty",
    "archived": "Archived",
}
# Statuses a booked print moves to "active" (the spool is in use).
UNUSED_STATUSES = frozenset({"new", "opened", "drying"})


def _words(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", value.lower())


def display_name(vendor: str | None, material: str | None, name: str | None) -> str:
    """ "Vendor Material Name" as on the spool label, e.g. "Prusament PLA Galaxy
    Black"; parts the name already contains are left out ("Prusament PLA
    Galaxy Black" with vendor "Prusa" stays as it is)."""
    name = (name or "").strip()
    lowered = name.lower()
    parts: list[str] = []
    vendor = (vendor or "").strip()
    if vendor:
        first = (_words(vendor) or [""])[0]
        named = _words(name)
        already = (
            bool(
                named
                and first
                and (named[0].startswith(first) or first.startswith(named[0]))
            )
            or vendor.lower() in lowered
        )
        if not already:
            parts.append(vendor)
    material = (material or "").strip()
    if material and material.lower() not in lowered:
        parts.append(material)
    if name:
        parts.append(name)
    return " ".join(parts)


class SpoolStatus(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    key: str
    label: str


class InventoryError(DomainError):
    """The inventory could not be reached or answered unexpectedly.

    `may_have_arrived` is False when the request certainly did not change
    anything (no connection, client error), so a retry cannot book twice.
    """

    def __init__(self, detail: str, may_have_arrived: bool = True):
        super().__init__(status_code=502, detail=detail)
        self.may_have_arrived = may_have_arrived


class InventoryStatus(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    provider: ProviderName | None = None
    label: str | None = None
    enabled: bool
    reachable: bool = False
    version: str | None = None
    error: str | None = None
    # Newest filament profile sync of the active external inventory.
    last_sync_at: datetime | None = None
    # Failed usage bookings (see usage.pending_usage).
    pending_usage: int = 0
    # Printer tools, tags and thresholds referring to another inventory.
    foreign_references: int = 0


class Spool(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: int
    # The inventory's filament of this spool; matches FilamentProfile.external_id.
    filament_id: str | None = None
    # Synced filament profile of that filament (set by the API).
    profile_id: uuid.UUID | None = None
    name: str
    vendor: str | None = None
    material: str | None = None
    color_hex: str | None = None
    remaining_weight: float | None = None
    initial_weight: float | None = None
    # Empty spool (tare) in grams; measured gross weight minus this = remaining.
    spool_weight: float | None = None
    location: str | None = None
    # Used to convert lengths to weights for inventories that book grams.
    diameter_mm: float | None = None
    density: float | None = None
    # Remaining weight at or below the low-stock threshold (set by the API).
    low_stock: bool = False
    # Effective threshold in grams and this spool's own value, if any.
    threshold_g: float | None = None
    low_stock_g: float | None = None
    # NFC tag UIDs assigned to the spool (normalized, see `normalize_uid`).
    tag_uids: list[str] = []
    # Life-cycle status (see SPOOL_STATUSES); None if the inventory has none.
    status: str | None = None
    status_label: str | None = None
    # Purchase price of this spool (app currency); prices its material.
    price: float | None = None
    # The spool in the leading inventory's web UI (set by the API).
    url: str | None = None
    # Failed bookings not yet in the inventory: grams (lengths converted when
    # possible) and number of entries (set by the API).
    pending_g: float | None = None
    pending_count: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def title(self) -> str:
        """Display name: vendor, material and name (see `display_name`)."""
        return display_name(self.vendor, self.material, self.name)


@dataclass
class InventoryFilament:
    """Material and named color for the filament library import."""

    material: str
    name: str
    color_hex: str | None = None


def normalize_uid(value: object) -> str:
    """'04:a1-b2 c3' -> '04A1B2C3' (tag UIDs as stored by different tools)."""
    return re.sub(r"[^0-9A-Fa-f]", "", str(value or "")).upper()


def grams(
    length_mm: float, diameter_mm: float | None, density: float | None
) -> float | None:
    """Filament weight of a length; None without diameter and density (g/cm³)."""
    if not diameter_mm or not density or diameter_mm <= 0 or density <= 0:
        return None
    volume_cm3 = math.pi * (diameter_mm / 2) ** 2 * length_mm / 1000
    return volume_cm3 * density


async def request_json(
    label: str,
    method: str,
    url: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
    **kwargs: Any,
) -> Any:
    try:
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False
        ) as client:
            response = await client.request(method, url, headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        # Without a connection nothing was sent; timeouts may have arrived.
        sent = not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)
        raise InventoryError(
            f"{label} is unreachable ({type(exc).__name__})", may_have_arrived=sent
        ) from exc
    if response.status_code == 404:
        raise DomainError(status_code=404, detail=f"Not found in {label}")
    if response.status_code in (401, 403):
        raise InventoryError(
            f"{label} rejected the credentials", may_have_arrived=False
        )
    if response.status_code >= 400:
        raise InventoryError(
            f"{label} returned HTTP {response.status_code}",
            may_have_arrived=response.status_code >= 500,
        )
    if response.status_code == 204 or not response.content:
        return None
    try:
        return response.json()
    except ValueError as exc:
        raise InventoryError(f"{label} returned invalid JSON") from exc

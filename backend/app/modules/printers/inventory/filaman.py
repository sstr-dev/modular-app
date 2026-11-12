"""FilaMan client (https://github.com/Fire-Devils/filaman-system), native API v1.

Authenticates with a user API key (`Authorization: ApiKey <key>`). FilaMan
books consumption in grams; lengths are converted with the spool's filament
diameter and density. Its Spoolman-compatible API is read-only, so the native
API is used throughout.
"""

from typing import Any

from app.core.exceptions import DomainError
from app.modules.printers.config import get_settings
from app.modules.printers.inventory.base import (
    InventoryFilament,
    Spool,
    grams,
    request_json,
)
from app.modules.printers.materials import color_hex

LABEL = "FilaMan"
PAGE_SIZE = 200
MAX_PAGES = 50


async def request(method: str, path: str, **kwargs) -> Any:
    settings = get_settings()
    key = (
        settings.FILAMAN_API_KEY.get_secret_value() if settings.FILAMAN_API_KEY else ""
    )
    return await request_json(
        LABEL,
        method,
        f"{settings.FILAMAN_URL}/api/v1{path}",
        timeout=settings.FILAMAN_TIMEOUT_SECONDS,
        headers={"Authorization": f"ApiKey {key}", "Accept": "application/json"},
        **kwargs,
    )


async def pages(path: str, **params) -> list[dict]:
    items: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        body = await request(
            "GET", path, params={**params, "page": page, "page_size": PAGE_SIZE}
        )
        batch = body.get("items") if isinstance(body, dict) else None
        if not isinstance(batch, list):
            break
        items.extend(item for item in batch if isinstance(item, dict))
        if len(batch) < PAGE_SIZE or len(items) >= int(body.get("total") or 0):
            break
    return items


def _color(filament: dict) -> tuple[str | None, str | None]:
    """First color of a filament: name and hex."""
    entries = sorted(
        (item for item in filament.get("colors") or [] if isinstance(item, dict)),
        key=lambda item: item.get("position") or 0,
    )
    for entry in entries:
        color = entry.get("color") or {}
        return (
            entry.get("display_name_override") or color.get("name"),
            color_hex(color.get("hex_code")),
        )
    return None, None


def to_spool(raw: dict, locations: dict[int, str] | None = None) -> Spool:
    filament = raw.get("filament") or {}
    manufacturer = filament.get("manufacturer") or {}
    metrics = raw.get("metrics") or {}
    color_name, hex_value = _color(filament)
    name = (
        " ".join(
            str(part) for part in (filament.get("designation"), color_name) if part
        )
        or filament.get("material_type")
        or f"Spool {raw['id']}"
    )
    remaining = metrics.get("effective_remaining_weight_g")
    return Spool(
        id=raw["id"],
        name=str(name)[:256],
        vendor=manufacturer.get("name"),
        material=filament.get("material_type"),
        color_hex=hex_value,
        remaining_weight=remaining
        if remaining is not None
        else raw.get("remaining_weight_g"),
        initial_weight=filament.get("raw_material_weight_g"),
        location=(locations or {}).get(raw.get("location_id")),
        diameter_mm=filament.get("diameter_mm"),
        density=filament.get("density_g_cm3"),
    )


async def _locations() -> dict[int, str]:
    try:
        return {
            item["id"]: str(item.get("name") or "")
            for item in await pages("/locations")
            if "id" in item
        }
    except DomainError:
        return {}


async def version() -> str | None:
    # Authenticated request: checks reachability and the API key.
    await request("GET", "/spools", params={"page": 1, "page_size": 1})
    return None


async def list_spools() -> list[Spool]:
    locations = await _locations()
    return [
        to_spool(item, locations)
        for item in await pages("/spools", include_metrics="true")
        if "id" in item
    ]


async def get_spool(spool_id: int) -> Spool:
    return to_spool(await request("GET", f"/spools/{spool_id}"))


async def filaments() -> list[InventoryFilament]:
    result = []
    for item in await pages("/filaments"):
        material = str(item.get("material_type") or "").strip()
        if not material:
            continue
        color_name, hex_value = _color(item)
        result.append(
            InventoryFilament(
                material=material,
                name=str(color_name or item.get("designation") or "").strip(),
                color_hex=hex_value,
            )
        )
    return result


async def use(
    spool_id: int, used_mm: float | None, used_g: float | None, note: str
) -> None:
    weight = used_g
    if not weight and used_mm:
        spool = await get_spool(spool_id)
        weight = grams(used_mm, spool.diameter_mm, spool.density)
    if not weight:
        raise DomainError(
            status_code=422,
            detail="Filament weight unknown; set diameter and density in FilaMan",
        )
    await request(
        "POST",
        f"/spools/{spool_id}/consumptions",
        json={"delta_weight_g": round(weight, 2), "note": note[:500]},
    )

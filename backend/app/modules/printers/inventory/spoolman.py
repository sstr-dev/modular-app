"""Spoolman client (https://github.com/Donkie/Spoolman), API v1.

Spoolman books usage by length (it converts with the filament's density) or,
without a length, by weight.
"""

from typing import Any

from app.core.exceptions import DomainError
from app.integrations.base import request_json
from app.modules.printers.inventory.base import (
    InventoryFilament,
    Spool,
)
from app.modules.printers.materials.colors import color_hex

LABEL = "Spoolman"


async def request(method: str, path: str, **kwargs: Any) -> Any:
    from app.modules.printers.settings import inventory_config

    config = await inventory_config()
    return await request_json(
        LABEL,
        method,
        f"{config.spoolman_url}/api/v1{path}",
        timeout=config.spoolman_timeout_seconds,
        **kwargs,
    )


def to_spool(raw: dict[str, Any]) -> Spool:
    filament = raw.get("filament") or {}
    vendor = filament.get("vendor") or {}
    name = filament.get("name") or filament.get("material") or f"Spool {raw['id']}"
    filament_id = filament.get("id")
    return Spool(
        id=raw["id"],
        filament_id=str(filament_id) if filament_id is not None else None,
        name=str(name)[:256],
        vendor=vendor.get("name"),
        material=filament.get("material"),
        color_hex=color_hex(filament.get("color_hex")),
        remaining_weight=raw.get("remaining_weight"),
        initial_weight=raw.get("initial_weight") or filament.get("weight"),
        spool_weight=raw.get("spool_weight") or filament.get("spool_weight"),
        location=raw.get("location") or None,
        diameter_mm=filament.get("diameter"),
        density=filament.get("density"),
        price=raw.get("price"),
    )


def web_url(base: str, spool_id: int) -> str:
    return f"{base}/spool/show/{spool_id}"


async def booked(spool_id: int, marker: str) -> bool | None:
    """Spoolman keeps no booking notes: whether a booking arrived is unknown."""
    del spool_id, marker
    return None


async def version() -> str | None:
    info = await request("GET", "/info")
    return info.get("version") if isinstance(info, dict) else None


async def list_spools() -> list[Spool]:
    rows = await request("GET", "/spool", params={"allow_archived": "false"})
    return [to_spool(row) for row in rows if isinstance(row, dict) and "id" in row]


async def get_spool(spool_id: int) -> Spool:
    return to_spool(await request("GET", f"/spool/{spool_id}"))


async def filaments() -> list[InventoryFilament]:
    result = []
    for item in await request("GET", "/filament"):
        material = str(item.get("material") or "").strip()
        if material:
            result.append(
                InventoryFilament(
                    material=material,
                    name=str(item.get("name") or "").strip(),
                    color_hex=color_hex(item.get("color_hex")),
                )
            )
    return result


async def use(
    spool_id: int, used_mm: float | None, used_g: float | None, note: str
) -> None:
    del note  # Spoolman's use endpoint has no comment field.
    body = (
        {"use_length": round(used_mm, 1)}
        if used_mm
        else {"use_weight": round(used_g or 0, 2)}
    )
    await request("PUT", f"/spool/{spool_id}/use", json=body)


async def measure(spool_id: int, gross_g: float, note: str) -> None:
    """Measured gross weight (Spoolman subtracts the spool weight)."""
    del note  # Spoolman's measure endpoint has no comment field.
    await request(
        "PUT", f"/spool/{spool_id}/measure", json={"weight": round(gross_g, 1)}
    )


# Spoolman stores one temperature each: mapped to the upper bound, the lower
# bound stays local. The vendor is a relation and is changed in Spoolman.
PROFILE_FIELDS = frozenset(
    {
        "name",
        "manufacturer",
        "material",
        "color_hex",
        "sku",
        "diameter_mm",
        "density",
        "nozzle_temp_max",
        "bed_temp_max",
        "filament_weight_g",
        "spool_weight_g",
        "price_per_kg",
    }
)
PROFILE_LOCKED = frozenset({"manufacturer"})
_PLAIN = {
    "name": "name",
    "material": "material",
    "sku": "article_number",
    "diameter_mm": "diameter",
    "density": "density",
    "nozzle_temp_max": "settings_extruder_temp",
    "bed_temp_max": "settings_bed_temp",
    "filament_weight_g": "weight",
    "spool_weight_g": "spool_weight",
}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def to_profile(raw: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {
        "manufacturer": (raw.get("vendor") or {}).get("name"),
        "color_hex": color_hex(raw.get("color_hex")),
    }
    for field, source in _PLAIN.items():
        value = raw.get(source)
        values[field] = (
            value if field in ("name", "material", "sku") else _number(value)
        )
    # Spoolman stores the price per spool.
    price, weight = _number(raw.get("price")), values["filament_weight_g"]
    values["price_per_kg"] = (
        round(price * 1000 / weight, 2) if price is not None and weight else None
    )
    return values


async def profiles() -> list[tuple[str, dict[str, Any]]]:
    return [
        (str(item["id"]), to_profile(item))
        for item in await request("GET", "/filament")
        if isinstance(item, dict) and "id" in item
    ]


def profile_patch(changes: dict[str, Any], merged: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {
        _PLAIN[field]: value for field, value in changes.items() if field in _PLAIN
    }
    for field in ("nozzle_temp_max", "bed_temp_max"):
        if field in changes and changes[field] is not None:
            body[_PLAIN[field]] = round(changes[field])
    if "color_hex" in changes:
        body["color_hex"] = (changes["color_hex"] or "").lstrip("#") or None
    if "price_per_kg" in changes or (
        "filament_weight_g" in changes and merged["price_per_kg"] is not None
    ):
        weight = merged["filament_weight_g"]
        if merged["price_per_kg"] is not None and not weight:
            raise DomainError(
                status_code=422,
                detail="Spoolman stores the price per spool: set the filament weight",
            )
        body["price"] = (
            None
            if merged["price_per_kg"] is None
            else round(merged["price_per_kg"] * weight / 1000, 2)
        )
    return body


async def update_profile(
    external_id: str, changes: dict[str, Any], merged: dict[str, Any]
) -> None:
    body = profile_patch(changes, merged)
    if body:
        await request("PATCH", f"/filament/{int(external_id)}", json=body)

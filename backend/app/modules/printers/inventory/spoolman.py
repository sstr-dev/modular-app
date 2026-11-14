"""Spoolman client (https://github.com/Donkie/Spoolman), API v1.

Spoolman books usage by length (it converts with the filament's density) or,
without a length, by weight.
"""

from typing import Any

from app.modules.printers.inventory.base import (
    InventoryFilament,
    Spool,
    request_json,
)
from app.modules.printers.materials import color_hex

LABEL = "Spoolman"


async def request(method: str, path: str, **kwargs) -> Any:
    from app.modules.printers.settings import inventory_config

    config = await inventory_config()
    return await request_json(
        LABEL,
        method,
        f"{config.spoolman_url}/api/v1{path}",
        timeout=config.spoolman_timeout_seconds,
        **kwargs,
    )


def to_spool(raw: dict) -> Spool:
    filament = raw.get("filament") or {}
    vendor = filament.get("vendor") or {}
    name = filament.get("name") or filament.get("material") or f"Spool {raw['id']}"
    return Spool(
        id=raw["id"],
        name=str(name)[:256],
        vendor=vendor.get("name"),
        material=filament.get("material"),
        color_hex=color_hex(filament.get("color_hex")),
        remaining_weight=raw.get("remaining_weight"),
        initial_weight=raw.get("initial_weight") or filament.get("weight"),
        location=raw.get("location") or None,
        diameter_mm=filament.get("diameter"),
        density=filament.get("density"),
    )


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

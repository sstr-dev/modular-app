"""FilaMan client (https://github.com/Fire-Devils/filaman-system), native API v1.

Authenticates with a user API key (`Authorization: ApiKey <key>`). FilaMan
books consumption in grams; lengths are converted with the spool's filament
diameter and density. Its Spoolman-compatible API is read-only, so the native
API is used throughout.
"""

import time
from typing import Any

from pydantic import BaseModel, JsonValue

from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.integrations.base import request_json
from app.modules.printers.inventory import custom_fields
from app.modules.printers.inventory.base import (
    InventoryFilament,
    Spool,
    SpoolStatus,
    grams,
    normalize_uid,
)
from app.modules.printers.materials.colors import color_hex

LABEL = "FilaMan"
STATUS_CACHE_SECONDS = 600
_status_cache: list[Any] = []
# A FilaMan spool holds up to two NFC tag UIDs.
RFID_SLOTS = ("rfid_uid", "rfid_uid_2")
PAGE_SIZE = 200
MAX_PAGES = 50


async def request(method: str, path: str, **kwargs: Any) -> Any:
    from app.modules.printers.settings import inventory_config

    config = await inventory_config()
    key = config.filaman_api_key.get_secret_value() if config.filaman_api_key else ""
    return await request_json(
        LABEL,
        method,
        f"{config.filaman_url}/api/v1{path}",
        timeout=config.filaman_timeout_seconds,
        headers={"Authorization": f"ApiKey {key}", "Accept": "application/json"},
        **kwargs,
    )


async def pages(path: str, **params: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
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


def _color(filament: dict[str, Any]) -> tuple[str | None, str | None]:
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


def to_spool(
    raw: dict[str, Any],
    locations: dict[int, str] | None = None,
    statuses: dict[int, SpoolStatus] | None = None,
) -> Spool:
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
    status = (statuses or {}).get(raw.get("status_id"))  # type: ignore[arg-type]
    filament_id = raw.get("filament_id") or filament.get("id")
    return Spool(
        id=raw["id"],
        filament_id=str(filament_id) if filament_id is not None else None,
        name=str(name)[:256],
        vendor=manufacturer.get("name"),
        material=filament.get("material_type"),
        color_hex=hex_value,
        remaining_weight=remaining
        if remaining is not None
        else raw.get("remaining_weight_g"),
        initial_weight=filament.get("raw_material_weight_g"),
        spool_weight=raw.get("empty_spool_weight_g")
        or filament.get("default_spool_weight_g"),
        location=(locations or {}).get(location_id)
        if isinstance(location_id := raw.get("location_id"), int)
        else None,
        status=status.key if status else None,
        status_label=status.label if status else None,
        # FilaMan's own link (needs its PUBLIC_URL); else built from our URL.
        url=raw.get("web_url") or None,
        diameter_mm=filament.get("diameter_mm"),
        density=filament.get("density_g_cm3"),
        price=raw.get("purchase_price"),
        tag_uids=[
            normalize_uid(raw[slot])
            for slot in RFID_SLOTS
            if normalize_uid(raw.get(slot))
        ],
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


async def _statuses() -> dict[int, SpoolStatus]:
    """Status id -> key and label (FilaMan's status table, cached briefly)."""
    now = time.monotonic()
    if _status_cache and now - _status_cache[0] < STATUS_CACHE_SECONDS:
        cached: dict[int, SpoolStatus] = _status_cache[1]
        return cached
    try:
        rows = await request("GET", "/spools/statuses")
    except DomainError:
        return {}
    result = {
        item["id"]: SpoolStatus(
            key=str(item["key"]), label=str(item.get("label") or item["key"])
        )
        for item in rows or []
        if isinstance(item, dict) and "id" in item and "key" in item
    }
    _status_cache[:] = [now, result]
    return result


async def statuses() -> list[SpoolStatus]:
    return list((await _statuses()).values())


async def set_status(spool_id: int, status: str, note: str) -> None:
    """Change the status (needs the key's `spool_events:create_status`)."""
    await request(
        "POST",
        f"/spools/{spool_id}/status",
        json={"status": status, "note": note[:500]},
    )


async def list_spools() -> list[Spool]:
    locations = await _locations()
    states = await _statuses()
    return [
        to_spool(item, locations, states)
        for item in await pages("/spools", include_metrics="true")
        if "id" in item
    ]


async def get_spool(spool_id: int) -> Spool:
    return to_spool(
        await request("GET", f"/spools/{spool_id}"), statuses=await _statuses()
    )


def web_url(base: str, spool_id: int) -> str:
    return f"{base}/spools/{spool_id}"


# Newest spool events searched for a booking marker or a move (2 pages).
EVENT_PAGES = 2


# Every printer tool is a FilaMan location (one per tool, e.g. 8 for an INDX),
# found again by its identifier, so renaming the printer renames them. Tool 0
# keeps the printer's identifier whatever the tool count.
IDENTIFIER_PREFIX = "modular-app:"


def printer_identifier(printer_id: Any, tool: int = 0) -> str:
    suffix = f":T{tool}" if tool else ""
    return f"{IDENTIFIER_PREFIX}{printer_id}{suffix}"


def _ours(location: dict[str, Any] | None) -> bool:
    return str((location or {}).get("identifier") or "").startswith(IDENTIFIER_PREFIX)


def _driver_managed(location: dict[str, Any] | None) -> bool:
    """AMS/slot location of a FilaMan printer driver plugin; left to it."""
    fields = (location or {}).get("custom_fields")
    managed = fields.get("managed_by") if isinstance(fields, dict) else None
    return isinstance(managed, str) and managed.endswith("_plugin")


async def _location_rows() -> dict[int, dict[str, Any]]:
    return {item["id"]: item for item in await pages("/locations") if "id" in item}


async def tool_location(
    printer_id: Any, tool: int, name: str, create: bool
) -> int | None:
    """Id of a printer tool's location; created (or renamed) when `create`."""
    wanted = printer_identifier(printer_id, tool)
    for item in (await _location_rows()).values():
        if item.get("identifier") != wanted:
            continue
        if create and item.get("name") != name:
            await request("PATCH", f"/locations/{item['id']}", json={"name": name})
        return int(item["id"])
    if not create:
        return None
    created = await request(
        "POST", "/locations", json={"name": name, "identifier": wanted}
    )
    return int(created["id"])


async def move(spool_id: int, location_id: int | None, note: str) -> None:
    """Move a spool (needs the key's `spool_events:create_move_location`)."""
    await request(
        "POST",
        f"/spools/{spool_id}/move",
        json={"location_id": location_id, "note": note[:500]},
    )


async def load_at(spool_id: int, location_id: int, note: str) -> bool:
    """Move the spool to the tool's location; False when already there or in
    a printer driver's slot."""
    raw = await request("GET", f"/spools/{spool_id}")
    current = raw.get("location_id")
    if current == location_id:
        return False
    if current is not None and _driver_managed((await _location_rows()).get(current)):
        return False
    await move(spool_id, location_id, note)
    return True


async def unload_from(spool_id: int, location_id: int, note: str) -> str | None:
    """Move the spool back to where it was before it came to a printer tool
    (moves between tools are skipped). None when it is not at the tool's
    location anymore; else the name of the location ("" for none)."""
    raw = await request("GET", f"/spools/{spool_id}")
    if raw.get("location_id") != location_id:
        return None
    rows = await _location_rows()
    previous: int | None = None
    for page in range(1, EVENT_PAGES + 1):
        body = await request(
            "GET",
            f"/spools/{spool_id}/events",
            params={"page": page, "page_size": PAGE_SIZE},
        )
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list):
            break
        found = next(
            (
                item
                for item in items
                if isinstance(item, dict)
                and item.get("event_type") == "move_location"
                and _ours(rows.get(item.get("to_location_id")))  # type: ignore[arg-type]
                and not _ours(rows.get(item.get("from_location_id")))  # type: ignore[arg-type]
            ),
            None,
        )
        if found is not None:
            previous = found.get("from_location_id")
            break
        if len(items) < PAGE_SIZE:
            break
    await move(spool_id, previous, note)
    if previous is None:
        return ""
    return str(rows.get(previous, {}).get("name") or "")


async def booked(spool_id: int, marker: str) -> bool:
    """A consumption with the marker in its note exists (idempotent retry).

    Needs the API key's `spool_events:read` permission.
    """
    for page in range(1, EVENT_PAGES + 1):
        body = await request(
            "GET",
            f"/spools/{spool_id}/events",
            params={"page": page, "page_size": PAGE_SIZE},
        )
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list):
            return False
        if any(
            isinstance(item, dict) and marker in str(item.get("note") or "")
            for item in items
        ):
            return True
        if len(items) < PAGE_SIZE:
            return False
    return False


async def measure(spool_id: int, gross_g: float, note: str) -> None:
    """Measured gross weight; FilaMan subtracts the spool's tare itself."""
    await request(
        "POST",
        f"/spools/{spool_id}/measurements",
        json={"measured_weight_g": round(gross_g, 1), "note": note[:500]},
    )


# NFC tag UIDs: FilaMan's own spool fields (shared with FilaMan stations).


async def spool_by_uid(uid: str) -> Spool | None:
    """The spool holding the tag UID in one of its RFID slots."""
    wanted = normalize_uid(uid)
    for item in await pages("/spools", search=wanted, include_metrics="true"):
        if "id" in item and wanted in to_spool(item).tag_uids:
            return to_spool(item, statuses=await _statuses())
    return None


async def assign_uid(spool_id: int, uid: str) -> None:
    """Put the UID into a free RFID slot (FilaMan removes it from other spools)."""
    wanted = normalize_uid(uid)
    raw = await request("GET", f"/spools/{spool_id}")
    held = {slot: normalize_uid(raw.get(slot)) for slot in RFID_SLOTS}
    if wanted in held.values():
        return
    free = next((slot for slot, value in held.items() if not value), None)
    if free is None:
        raise DomainError(
            status_code=409,
            detail="The spool already has two tags in FilaMan; remove one first",
        )
    await request("PATCH", f"/spools/{spool_id}", json={free: wanted})


async def release_uid(spool_id: int, uid: str) -> None:
    wanted = normalize_uid(uid)
    raw = await request("GET", f"/spools/{spool_id}")
    changes = {
        slot: None for slot in RFID_SLOTS if normalize_uid(raw.get(slot)) == wanted
    }
    if changes:
        await request("PATCH", f"/spools/{spool_id}", json=changes)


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


# Filament profile fields stored in FilaMan; manufacturer and colors are
# relations there and are changed in FilaMan.
PROFILE_FIELDS = frozenset(
    {
        "name",
        "manufacturer",
        "material",
        "color_name",
        "color_hex",
        "sku",
        "diameter_mm",
        "density",
        "nozzle_temp_min",
        "nozzle_temp_max",
        "bed_temp_min",
        "bed_temp_max",
        "chamber_temp",
        "fan_min_percent",
        "fan_max_percent",
        "drying_temp",
        "drying_hours",
        "max_volumetric_speed",
        "flow_ratio",
        "pressure_advance",
        "filament_weight_g",
        "spool_weight_g",
        "price_per_kg",
    }
)
PROFILE_LOCKED = frozenset({"manufacturer", "color_name", "color_hex"})
# Profile field -> FilaMan filament field (1:1 copies).
_PLAIN = {
    "name": "designation",
    "material": "material_type",
    "sku": "manufacturer_sku",
    "diameter_mm": "diameter_mm",
    "density": "density_g_cm3",
    "chamber_temp": "chamber_temp_c",
    "drying_temp": "drying_temp_c",
    "drying_hours": "drying_time_hours",
    "max_volumetric_speed": "max_volumetric_speed_mm3_s",
    "flow_ratio": "flow_ratio",
    "pressure_advance": "pressure_advance_k",
    "filament_weight_g": "raw_material_weight_g",
    "spool_weight_g": "default_spool_weight_g",
}
# Profile min/max pairs -> FilaMan range objects {"min": .., "max": ..}.
_RANGES = {
    "extruder_temp_range_c": ("nozzle_temp_min", "nozzle_temp_max"),
    "bed_temp_range_c": ("bed_temp_min", "bed_temp_max"),
    "cooling_fan_range_percent": ("fan_min_percent", "fan_max_percent"),
}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def to_profile(
    raw: dict[str, Any], mapping: list[tuple[str, str]] | None = None
) -> dict[str, Any]:
    """Profile values of a FilaMan filament; empty standard fields are filled
    from its custom fields per `mapping` (setting `filaman_custom_fields`)."""
    values = _standard_profile(raw)
    if mapping:
        values.update(custom_fields.fill(values, raw.get("custom_fields"), mapping))
    return values


def _standard_profile(raw: dict[str, Any]) -> dict[str, Any]:
    color_name, hex_value = _color(raw)
    values: dict[str, Any] = {
        "manufacturer": (raw.get("manufacturer") or {}).get("name"),
        "color_name": color_name,
        "color_hex": hex_value,
    }
    for field, source in _PLAIN.items():
        value = raw.get(source)
        values[field] = (
            value if field in ("name", "material", "sku") else _number(value)
        )
    for source, (low, high) in _RANGES.items():
        bounds = raw.get(source)
        if not isinstance(bounds, dict):
            bounds = {}
        values[low] = _number(bounds.get("min"))
        values[high] = _number(bounds.get("max"))
    # FilaMan stores the price per spool.
    price, weight = _number(raw.get("price")), values["filament_weight_g"]
    values["price_per_kg"] = (
        round(price * 1000 / weight, 2) if price is not None and weight else None
    )
    return values


async def _mapping() -> list[tuple[str, str]]:
    from app.modules.printers.settings import inventory_config

    return custom_fields.parse((await inventory_config()).filaman_custom_fields)


async def profiles() -> list[tuple[str, dict[str, Any]]]:
    mapping = await _mapping()
    return [
        (str(item["id"]), to_profile(item, mapping))
        for item in await pages("/filaments")
        if "id" in item
    ]


class StandardFieldFill(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    filament_id: int
    name: str
    # Profile field -> value taken from the custom fields.
    values: dict[str, JsonValue]


async def fill_standard_fields(apply: bool) -> list[StandardFieldFill]:
    """Copy mapped custom field values into empty FilaMan standard fields.

    Without `apply` only the planned changes are returned. Local-only fields
    (notes) are never written; existing standard values are never replaced.
    """
    mapping = await _mapping()
    result = []
    for item in await pages("/filaments"):
        if "id" not in item:
            continue
        standard = _standard_profile(item)
        found = custom_fields.fill(standard, item.get("custom_fields"), mapping)
        changes = {
            field: value
            for field, value in found.items()
            if field in PROFILE_FIELDS and field not in PROFILE_LOCKED
        }
        if not changes:
            continue
        name = " ".join(
            str(part)
            for part in (
                (item.get("manufacturer") or {}).get("name"),
                item.get("designation"),
            )
            if part
        )
        result.append(
            StandardFieldFill(filament_id=item["id"], name=name, values=changes)
        )
        if apply:
            await update_profile(str(item["id"]), changes, {**standard, **changes})
    return result


def profile_patch(changes: dict[str, Any], merged: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {
        _PLAIN[field]: value for field, value in changes.items() if field in _PLAIN
    }
    for target, (low, high) in _RANGES.items():
        if low in changes or high in changes:
            body[target] = {"min": merged[low], "max": merged[high]}
    if "price_per_kg" in changes or (
        "filament_weight_g" in changes and merged["price_per_kg"] is not None
    ):
        weight = merged["filament_weight_g"]
        if merged["price_per_kg"] is not None and not weight:
            raise DomainError(
                status_code=422,
                detail="FilaMan stores the price per spool: set the filament weight",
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
        await request("PATCH", f"/filaments/{int(external_id)}", json=body)

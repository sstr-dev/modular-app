"""Profile values from an inventory's custom fields (FilaMan `custom_fields`).

The mapping is a setting, `field=path` pairs separated by `;` or new lines:
`field` is a filament profile field, or `nozzle_temp` / `bed_temp` for a
min/max range; `path` is a dotted key into the filament's custom fields (e.g.
`spoolman_extra.default_temp_c`, left by FilaMan's Spoolman import). Values only
fill fields that are empty in the inventory's standard fields; they are never
written back implicitly (see `fill_standard_fields` for the explicit action).
"""

import json
import re
from typing import Any

RANGES = {
    "nozzle_temp": ("nozzle_temp_min", "nozzle_temp_max"),
    "bed_temp": ("bed_temp_min", "bed_temp_max"),
}
TEXT_FIELDS = frozenset(
    {"name", "manufacturer", "material", "color_name", "sku", "notes"}
)


def _profile_fields() -> tuple[str, ...]:
    from app.modules.printers.materials.profiles import FIELDS

    return FIELDS


def parse(text: str | None) -> list[tuple[str, str]]:
    """`(field, path)` pairs; ValueError for unknown fields or bad entries."""
    pairs = []
    fields = set(_profile_fields()) | set(RANGES)
    for entry in re.split(r"[;\n]", text or ""):
        entry = entry.strip()
        if not entry:
            continue
        field, separator, path = (part.strip() for part in entry.partition("="))
        if not separator or not path or not re.fullmatch(r"[\w.-]+", path):
            raise ValueError(
                f"Custom field mapping: expected field=path, got {entry!r}"
            )
        if field not in fields:
            raise ValueError(f"Custom field mapping: unknown profile field {field!r}")
        pairs.append((field, path))
    return pairs


def lookup(custom: Any, path: str) -> Any:
    value = custom
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip())
    except TypeError, ValueError:
        return None
    return int(number) if number.is_integer() else number


def _range(value: Any) -> tuple[float | None, float | None]:
    """[220, 260], "[220,260]", "220-260" or a single value (upper bound)."""
    if isinstance(value, str):
        text = value.strip()
        try:
            value = json.loads(text)
        except ValueError:
            match = re.fullmatch(r"(-?[\d.]+)\s*[-–/]\s*(-?[\d.]+)", text)
            value = list(match.groups()) if match else text
    if isinstance(value, list | tuple) and len(value) == 2:
        return _number(value[0]), _number(value[1])
    return None, _number(value)


def values(custom: Any, mapping: list[tuple[str, str]]) -> dict[str, Any]:
    """Profile values found in the custom fields (unconvertible ones skipped)."""
    result: dict[str, Any] = {}
    for field, path in mapping:
        raw = lookup(custom, path)
        if raw in (None, "", [], {}):
            continue
        if field in RANGES:
            low, high = _range(raw)
            for name, value in zip(RANGES[field], (low, high), strict=True):
                if value is not None:
                    result.setdefault(name, value)
        elif field in TEXT_FIELDS:
            result.setdefault(field, str(raw).strip())
        elif (number := _number(raw)) is not None:
            result.setdefault(field, number)
    return result


def fill(
    profile: dict[str, Any], custom: Any, mapping: list[tuple[str, str]]
) -> dict[str, Any]:
    """Fields of `profile` that are empty and found in the custom fields."""
    return {
        field: value
        for field, value in values(custom, mapping).items()
        if profile.get(field) in (None, "")
    }

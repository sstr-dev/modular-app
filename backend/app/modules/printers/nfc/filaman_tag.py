"""FilaMan tag codec: JSON payload of an NDEF record (MIME `application/json`).

FilaMan stations write NTAG213/215/216 tags with one JSON record (format
observed in FilaMan-System, not copied):

- spool tag: `{"spool_id": "<FilaMan spool id>", ...}` (`spool_id` first, a
  string; older tags use `sm_id`); "0" means no spool;
- location tag: `{"location_id": <number>, "spool_id": "0"}`;
- optional "extended data" with the OpenSpool fields (`protocol` "openspool"
  or "filaman", `version`, `type`, `color_hex`, `brand`, `min_temp`,
  `max_temp`), so OpenSpool readers understand the tag as well.

A tag counts as FilaMan when it names a spool or a location, or says
`protocol: "filaman"`; plain OpenSpool tags stay OpenSpool.
"""

import json
from typing import Any

from app.modules.printers.nfc import openspool
from app.modules.printers.nfc.ndef import TagError

PROTOCOL = "filaman"
NO_SPOOL = "0"
FIELDS = ("spool_id", "sm_id", "location_id")


def _load(payload: bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _id(value: Any) -> int | None:
    """Positive id from a string or number; None for "0", empty or invalid."""
    if isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip())
    except TypeError, ValueError:
        return None
    return number if number > 0 else None


def spool_id(data: dict[str, Any]) -> int | None:
    return _id(data.get("spool_id", data.get("sm_id")))


def location_id(data: dict[str, Any]) -> int | None:
    return _id(data.get("location_id"))


def is_filaman(payload: bytes) -> bool:
    data = _load(payload)
    if data is None:
        return False
    return (
        spool_id(data) is not None
        or location_id(data) is not None
        or str(data.get("protocol", "")).lower() == PROTOCOL
    )


def decode(payload: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    """Known fields (ids and OpenSpool data) and unknown ones."""
    data = _load(payload)
    if data is None:
        raise TagError("Invalid FilaMan JSON")
    known_keys = (*FIELDS, *openspool.FIELDS, *openspool.OPTIONAL)
    known = {key: data[key] for key in known_keys if key in data}
    unknown = {key: value for key, value in data.items() if key not in known}
    return known, unknown


def encode(spool: int, extended: dict[str, Any] | None = None) -> bytes:
    """A spool tag: `spool_id` first (as FilaMan writes it), then the OpenSpool
    fields if given (strings, like the reference)."""
    values: dict[str, Any] = {"spool_id": str(spool)}
    if extended:
        values.update(
            {"protocol": openspool.PROTOCOL, "version": openspool.VERSION}
            | {
                key: str(value)
                for key, value in extended.items()
                if value is not None and key not in ("protocol", "version")
            }
        )
    return json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode()

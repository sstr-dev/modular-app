"""OpenSpool codec: JSON payload of an NDEF record (MIME `application/json`).

OpenSpool (https://openspool.io) stores a small JSON object, usually on
NTAG215/216 tags; FilaMan writes the same format. Base fields (all strings):
`protocol` ("openspool"), `version`, `type` (material), `color_hex` (RRGGBB
without '#'), `brand`, `min_temp`, `max_temp` (nozzle). Other keys are kept
and reported as unknown.
"""

import json
from typing import Any

from app.modules.printers.nfc.ndef import TagError

MIME_TYPE = "application/json"
PROTOCOL = "openspool"
VERSION = "1.0"
FIELDS = ("protocol", "version", "type", "color_hex", "brand", "min_temp", "max_temp")
# Optional fields some writers add.
OPTIONAL = ("subtype",)


def is_openspool(payload: bytes) -> bool:
    try:
        data = json.loads(payload)
    except ValueError:
        return False
    return isinstance(data, dict) and str(data.get("protocol", "")).lower() == PROTOCOL


def decode(payload: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    """Known and unknown fields of the payload."""
    try:
        data = json.loads(payload)
    except ValueError:
        raise TagError("Invalid OpenSpool JSON") from None
    if not isinstance(data, dict):
        raise TagError("Invalid OpenSpool JSON")
    known = {key: data[key] for key in (*FIELDS, *OPTIONAL) if key in data}
    unknown = {key: value for key, value in data.items() if key not in known}
    return known, unknown


def encode(fields: dict[str, Any]) -> bytes:
    """Compact JSON; numbers are written as strings like the reference does."""
    values = {"protocol": PROTOCOL, "version": VERSION}
    values.update(
        {
            key: str(value)
            for key, value in fields.items()
            if value is not None and key not in values
        }
    )
    return json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode()


def temperature(value: Any) -> int | None:
    try:
        return round(float(value))
    except TypeError, ValueError:
        return None

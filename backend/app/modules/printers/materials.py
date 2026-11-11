"""Readable names for material codes reported by printers' material units.

Creality CFS spools carry an RFID code: three digits for the vendor/series and
three for the material. The table lists commonly observed codes; unknown codes
are shown as reported. Extend MATERIAL_CODES as new spools appear.
"""

import re

MATERIAL_CODES: dict[str, str] = {
    "100001": "PLA",
    "100002": "PLA+",
    "100003": "PETG",
    "100004": "ABS",
    "100005": "TPU",
    "100006": "ASA",
    "100007": "PC",
    "100008": "Nylon",
    "104001": "Hyper PLA",
    "104002": "Hyper PLA+",
    "104003": "Hyper PETG",
    "104004": "Hyper ABS",
    "108001": "CR-PLA",
    "108002": "Ender PLA",
    "108003": "Ender PETG",
}


def material_name(code: str | None) -> str | None:
    return MATERIAL_CODES.get(code.strip()) if code else None


def color_hex(raw: str | None) -> str | None:
    """'#F7B30F', 'F7B30F' or CFS-style '0F7B30F' -> '#F7B30F'; else None."""
    if not raw:
        return None
    value = raw.strip().lstrip("#")
    if len(value) == 7 and value.startswith("0"):
        value = value[1:]
    if len(value) == 8:  # RRGGBBAA
        value = value[:6]
    return f"#{value.upper()}" if re.fullmatch(r"[0-9a-fA-F]{6}", value) else None

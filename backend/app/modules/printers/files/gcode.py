"""Slicer metadata from G-code comments and binary G-code (PrusaSlicer, Orca, Cura).

Text G-code: only the head and tail are scanned; slicers write the summary at the
top (Cura, Orca) or append their configuration at the end (PrusaSlicer).
Binary G-code (`.bgcode`, Prusa): the metadata blocks before the first G-code
block are read. Every value is optional; unknown formats yield no metadata.

Multi-tool printers (e.g. Prusa INDX, XL) produce per-tool lists such as
`filament used [g] = 0.00, 12.30` (one value per extruder, unused ones 0) and
`filament_type = PLA;PETG`; they are returned in `tools`, indexed by tool.
"""

import re
import struct
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

from app.modules.printers.materials.colors import color_hex

HEAD_BYTES = 128 * 1024
TAIL_BYTES = 512 * 1024
MAX_TOOLS = 16
BGCODE_MAGIC = b"GCDE"
# Metadata blocks larger than this are ignored (slicer config is ~100 KiB).
BGCODE_MAX_BLOCK = 4 * 1024 * 1024
BGCODE_GCODE_BLOCK = 1
BGCODE_THUMBNAIL_BLOCK = 5


@dataclass
class ToolUsage:
    """Planned use of one tool (extruder) according to the slicer."""

    index: int
    filament_type: str | None = None
    color_hex: str | None = None
    used_mm: float | None = None
    used_g: float | None = None
    nozzle_diameter: float | None = None


@dataclass
class GcodeMetadata:
    slicer: str | None = None
    printer_model: str | None = None
    filament_type: str | None = None
    filament_brand: str | None = None
    estimated_seconds: float | None = None
    filament_used_mm: float | None = None
    filament_used_g: float | None = None
    layer_height: float | None = None
    nozzle_diameter: float | None = None
    parts_per_plate: int | None = None
    # Number of tools the file was sliced for; per-tool details when more than one.
    tool_count: int | None = None
    tools: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_duration(text: str) -> float | None:
    """'1d 2h 3m 4s' or '2h 5m' -> seconds."""
    total, found = 0.0, False
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text.lower()):
        total += float(amount) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        found = True
    return total if found else None


def _number(text: str) -> float | None:
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group()) if match else None


def _first(text: str) -> str:
    """First value of a ';'-separated per-extruder list, unquoted."""
    return text.split(";")[0].strip().strip('"').strip() or ""


def _items(text: str) -> list[str]:
    """Per-tool list: config values use ';', statistics use ','."""
    parts = text.split(";") if ";" in text else text.split(",")
    return [part.strip().strip('"').strip() for part in parts][:MAX_TOOLS]


def _numbers(text: str) -> list[float | None]:
    return [_number(item) if item else None for item in _items(text)]


def _settings(text: str) -> dict[str, str]:
    """`; key = value` comment pairs; later occurrences win."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(";"):
            continue
        match = re.match(r";\s*([A-Za-z0-9_ \[\]().%-]+?)\s*[=:]\s*(.*)$", line)
        if match:
            values[match.group(1).strip().lower()] = match.group(2).strip()
    return values


def parse_metadata(head: bytes, tail: bytes, filename: str) -> GcodeMetadata:
    """Metadata of a text G-code file from its head and tail."""
    text = head.decode("utf-8", "replace") + "\n" + tail.decode("utf-8", "replace")
    return _metadata(_settings(text), text, filename)


def metadata_from_values(values: dict[str, str], filename: str) -> GcodeMetadata:
    """Metadata from raw key/value pairs, e.g. .bgcode blocks read by an agent."""
    return _metadata(
        {key.lower(): value for key, value in values.items()}, "", filename
    )


def parse_file(path: Path, filename: str) -> GcodeMetadata:
    """Metadata of a stored text or binary G-code file."""
    with path.open("rb") as handle:
        if handle.read(4) == BGCODE_MAGIC:
            handle.seek(0)
            return _metadata(bgcode_values(handle), "", filename)
        handle.seek(0)
        head = handle.read(HEAD_BYTES)
        size = handle.seek(0, 2)
        handle.seek(max(HEAD_BYTES, size - TAIL_BYTES))
        tail = handle.read()
    return parse_metadata(head, tail, filename)


def bgcode_values(handle: BinaryIO) -> dict[str, str]:
    """Key/value pairs of all metadata blocks; unsupported compression is skipped."""
    header = handle.read(10)
    if len(header) < 10 or header[:4] != BGCODE_MAGIC:
        return {}
    _version, checksum_type = struct.unpack("<IH", header[4:])
    checksum_size = 4 if checksum_type == 1 else 0
    values: dict[str, str] = {}
    while True:
        block = handle.read(8)
        if len(block) < 8:
            break
        kind, compression, uncompressed = struct.unpack("<HHI", block)
        stored = uncompressed
        if compression:
            raw = handle.read(4)
            if len(raw) < 4:
                break
            (stored,) = struct.unpack("<I", raw)
        if kind == BGCODE_GCODE_BLOCK:
            break
        parameters = 6 if kind == BGCODE_THUMBNAIL_BLOCK else 2
        if kind == BGCODE_THUMBNAIL_BLOCK or stored > BGCODE_MAX_BLOCK:
            handle.seek(parameters + stored + checksum_size, 1)
            continue
        encoding = handle.read(parameters)
        data = handle.read(stored)
        handle.seek(checksum_size, 1)
        if len(data) < stored or encoding != b"\x00\x00":
            continue
        text = _inflate(data, compression, uncompressed)
        if text is None:
            continue
        for line in text.splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip():
                values[key.strip().lower()] = value.strip()
    return values


def _inflate(data: bytes, compression: int, size: int) -> str | None:
    if compression == 0:
        return data.decode("utf-8", "replace")
    if compression != 1 or size > BGCODE_MAX_BLOCK:
        return None  # Heatshrink is only used for G-code blocks by PrusaSlicer.
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            inflater = zlib.decompressobj(wbits)
            return inflater.decompress(data, size).decode("utf-8", "replace")
        except zlib.error:
            continue
    return None


def _first_match(text: str, patterns: tuple[re.Pattern[str], ...]) -> str | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    return None


def _total(values: list[float | None]) -> float | None:
    numbers = [value for value in values if value is not None]
    return round(sum(numbers), 4) if numbers else None


def _metadata(values: dict[str, str], text: str, filename: str) -> GcodeMetadata:
    result = GcodeMetadata()

    generated = re.search(
        r";\s*(?:generated by|Generated with)\s+([^\r\n]+)", text, re.IGNORECASE
    )
    producer = values.get("producer")
    if generated:
        # "PrusaSlicer 2.8.1+linux on 2026-11-10 at 10:00:00 UTC" -> name and version.
        slicer = re.split(r"\s+on\s+\d{4}-", generated.group(1).strip())[0]
        result.slicer = slicer[:128]
    elif producer:
        result.slicer = producer[:128]
    elif "flavor" in values:
        result.slicer = "Cura"

    for key in ("printer_model", "printer_settings_id", "machine_name"):
        if values.get(key):
            result.printer_model = _first(values[key])[:128]
            break
    types: list[str] = []
    for key in ("filament_type", "material"):
        if values.get(key):
            types = _items(values[key])
            result.filament_type = (types[0] if types else "")[:64] or None
            break

    for key in ("filament_brand", "filament_vendor", "filament_settings_id"):
        if values.get(key):
            result.filament_brand = _first(values[key])[:128]
            break

    for key in (
        "estimated printing time (normal mode)",
        "total estimated time",
        "model printing time",
    ):
        if values.get(key):
            result.estimated_seconds = parse_duration(values[key])
            break
    if result.estimated_seconds is None and values.get("time"):
        result.estimated_seconds = _number(values["time"])  # Cura: ;TIME:1234

    used_mm: list[float | None] = []
    if values.get("filament used [mm]"):
        used_mm = _numbers(values["filament used [mm]"])
    elif values.get("filament used"):
        # Cura: ";Filament used: 1.23456m, 0.5m" (metres per extruder).
        used_mm = [
            value * 1000 if value is not None else None
            for value in _numbers(values["filament used"].replace("m", ""))
        ]
    result.filament_used_mm = _total(used_mm)
    used_g = (
        _numbers(values["filament used [g]"]) if values.get("filament used [g]") else []
    )
    for key in ("total filament used [g]", "total filament weight [g]"):
        if values.get(key):
            result.filament_used_g = _number(values[key])
            break
    else:
        result.filament_used_g = _total(used_g)

    if values.get("layer_height"):
        result.layer_height = _number(values["layer_height"])
    elif values.get("layer height"):
        result.layer_height = _number(values["layer height"])
    nozzles = (
        _numbers(values["nozzle_diameter"]) if values.get("nozzle_diameter") else []
    )
    if nozzles:
        result.nozzle_diameter = nozzles[0]

    colors = _items(
        values.get("filament_colour")
        or values.get("filament_color")
        or values.get("extruder_colour")
        or ""
    )
    count = max(len(types), len(used_mm), len(used_g), len(nozzles))
    if count:
        result.tool_count = count
    if count > 1:
        result.tools = [
            asdict(
                ToolUsage(
                    index=index,
                    filament_type=(types[index][:64] or None)
                    if index < len(types)
                    else None,
                    color_hex=color_hex(colors[index]) if index < len(colors) else None,
                    used_mm=used_mm[index] if index < len(used_mm) else None,
                    used_g=used_g[index] if index < len(used_g) else None,
                    nozzle_diameter=nozzles[index] if index < len(nozzles) else None,
                )
            )
            for index in range(count)
        ]

    # Print-farm convention: "12x Bracket_0.2mm_PLA.gcode" -> 12 parts per plate.
    plate = re.match(r"\s*(\d{1,4})\s*x[\s_-]", filename, re.IGNORECASE)
    if plate and int(plate.group(1)) > 0:
        result.parts_per_plate = int(plate.group(1))
    return result

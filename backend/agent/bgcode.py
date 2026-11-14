"""Metadata of Prusa binary G-code (`.bgcode`) read from a byte stream.

Only the metadata blocks at the start of the file are read (file, printer, print
and slicer metadata; thumbnails are skipped). Reading stops at the first G-code
block, so a print's metadata is available without downloading the whole file.
Selected keys are returned as raw strings; the backend interprets them
(app/modules/printers/files/gcode.py). Format: github.com/prusa3d/libbgcode
(doc/specifications.md).
"""

import struct
import zlib
from collections.abc import AsyncIterator

MAGIC = b"GCDE"
GCODE_BLOCK = 1
THUMBNAIL_BLOCK = 5
# Metadata blocks larger than this are skipped (slicer config is ~100 KiB).
MAX_BLOCK = 4 * 1024 * 1024
# Stop after this many bytes even without a G-code block (thumbnails included).
MAX_READ = 16 * 1024 * 1024
MAX_VALUE = 2048
# Keys the backend uses for usage, material and time per tool.
KEYS = frozenset(
    {
        "producer",
        "printer_model",
        "filament_type",
        "filament_colour",
        "extruder_colour",
        "filament_vendor",
        "filament_settings_id",
        "nozzle_diameter",
        "layer_height",
        "filament used [mm]",
        "filament used [g]",
        "total filament used [g]",
        "estimated printing time (normal mode)",
    }
)


class _Stream:
    def __init__(self, chunks: AsyncIterator[bytes]):
        self.chunks = chunks
        self.buffer = bytearray()
        self.consumed = 0
        self.done = False

    async def _fill(self, size: int) -> bool:
        while len(self.buffer) < size and not self.done:
            if self.consumed + len(self.buffer) >= MAX_READ:
                return False
            try:
                self.buffer += await anext(self.chunks)
            except StopAsyncIteration:
                self.done = True
        return len(self.buffer) >= size

    async def read(self, size: int) -> bytes | None:
        if not await self._fill(size):
            return None
        data = bytes(self.buffer[:size])
        del self.buffer[:size]
        self.consumed += size
        return data

    async def skip(self, size: int) -> bool:
        while size > 0:
            if not self.buffer and not await self._fill(1):
                return False
            step = min(size, len(self.buffer))
            del self.buffer[:step]
            self.consumed += step
            size -= step
        return True


def _inflate(data: bytes, compression: int, size: int) -> str | None:
    if compression == 0:
        return data.decode("utf-8", "replace")
    if compression != 1:
        return None  # Heatshrink is only used for G-code blocks by PrusaSlicer.
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return (
                zlib.decompressobj(wbits)
                .decompress(data, size)
                .decode("utf-8", "replace")
            )
        except zlib.error:
            continue
    return None


async def read_metadata(chunks: AsyncIterator[bytes]) -> dict[str, str]:
    """Selected metadata of a `.bgcode` stream; empty for other content."""
    stream = _Stream(chunks)
    header = await stream.read(10)
    if header is None or header[:4] != MAGIC:
        return {}
    _version, checksum_type = struct.unpack("<IH", header[4:])
    checksum = 4 if checksum_type == 1 else 0
    values: dict[str, str] = {}
    while (block := await stream.read(8)) is not None:
        kind, compression, size = struct.unpack("<HHI", block)
        stored = size
        if compression:
            raw = await stream.read(4)
            if raw is None:
                break
            (stored,) = struct.unpack("<I", raw)
        if kind == GCODE_BLOCK:
            break
        parameters = 6 if kind == THUMBNAIL_BLOCK else 2
        if kind == THUMBNAIL_BLOCK or stored > MAX_BLOCK or size > MAX_BLOCK:
            if not await stream.skip(parameters + stored + checksum):
                break
            continue
        encoding = await stream.read(parameters)
        data = await stream.read(stored)
        if data is None or not await stream.skip(checksum):
            break
        if encoding != b"\x00\x00":
            continue
        text = _inflate(data, compression, size)
        for line in (text or "").splitlines():
            key, separator, value = line.partition("=")
            key = key.strip().lower()
            if separator and key in KEYS:
                values[key] = value.strip()[:MAX_VALUE]
    return values

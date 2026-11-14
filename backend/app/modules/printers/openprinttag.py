"""OpenPrintTag codec: NFC-V tag memory <-> field values.

Implements the data format of https://specs.openprinttag.org: a Type 5
Capability Container, an NDEF TLV with one NDEF record of MIME type
`application/vnd.openprinttag`, and a payload of CBOR maps (meta, main and
optional auxiliary region). Unknown keys and enum items are preserved as
integers; deprecated keys are reported as unknown.

Tag images are the user memory as written by NFC tools (`.bin`), starting with
the Capability Container. `encode` lays out a fresh tag: main region after the
meta section, an auxiliary region aligned to 4-byte blocks at the end, and the
NDEF payload expanded to the whole capacity (as the specification recommends).
"""

import hashlib
import io
import math
import re
import struct
import uuid
from dataclasses import dataclass, field
from typing import Any

import cbor2

from app.core.exceptions import DomainError
from app.modules.printers.openprinttag_spec import (
    AUX_FIELDS,
    ENUMS,
    MAIN_FIELDS,
    META_FIELDS,
    MIME_TYPE,
    FieldDef,
)

# Usable size of an ICODE SLIX2 tag as written by the reference tools.
DEFAULT_CAPACITY = 312
MAX_SECTION = 512
AUX_SIZE = 32
MIN_AUX_SIZE = 16
BLOCK = 4
NDEF_TLV, NULL_TLV, TERMINATOR_TLV = 0x03, 0x00, 0xFE
TNF_MEDIA = 0x02

NAMESPACES = {
    "brand": uuid.UUID("5269dfb7-1559-440a-85be-aba5f3eff2d2"),
    "material": uuid.UUID("616fc86d-7d99-4953-96c7-46d2836b9be9"),
    "package": uuid.UUID("6f7d485e-db8d-4979-904e-a231cd6602b2"),
    "instance": uuid.UUID("31062f81-b5bd-4f86-a5f8-46367e841508"),
}


class TagError(DomainError):
    def __init__(self, detail: str):
        super().__init__(status_code=422, detail=detail)


@dataclass
class Section:
    values: dict[str, Any] = field(default_factory=dict)
    # Keys not in the specification (or deprecated), with their raw values.
    unknown: dict[int, Any] = field(default_factory=dict)


@dataclass
class Region:
    offset: int
    size: int
    used: int


@dataclass
class TagContent:
    meta: Section
    main: Section
    aux: Section | None
    regions: dict[str, Region]
    capacity: int
    # Other NDEF records, e.g. a URI record of the manufacturer.
    uris: list[str] = field(default_factory=list)


# UUIDs -----------------------------------------------------------------------


def _uuid5(namespace: str, *parts: bytes) -> uuid.UUID:
    # RFC 4122 v5 over the binary concatenation (uuid.uuid5 takes str only).
    digest = hashlib.sha1(NAMESPACES[namespace].bytes + b"".join(parts)).digest()
    return uuid.UUID(bytes=digest[:16], version=5)


def brand_uuid(brand_name: str) -> uuid.UUID:
    return _uuid5("brand", brand_name.encode())


def material_uuid(brand: uuid.UUID, material_name: str) -> uuid.UUID:
    return _uuid5("material", brand.bytes, material_name.encode())


def package_uuid(brand: uuid.UUID, gtin: int) -> uuid.UUID:
    return _uuid5("package", brand.bytes, str(gtin).encode())


def instance_uuid(tag_uid: bytes) -> uuid.UUID:
    return _uuid5("instance", tag_uid)


def uuids(main: dict[str, Any], tag_uid: bytes | None = None) -> dict[str, str]:
    """Explicit or derived UUIDs of brand, material, package and instance."""
    result: dict[str, str] = {}
    brand = main.get("brand_uuid")
    if brand is None and main.get("brand_name"):
        brand = str(brand_uuid(main["brand_name"]))
    if brand:
        result["brand_uuid"] = brand
        brand_id = uuid.UUID(brand)
        material = main.get("material_uuid")
        if material is None and main.get("material_name"):
            material = str(material_uuid(brand_id, main["material_name"]))
        if material:
            result["material_uuid"] = material
        package = main.get("package_uuid")
        if package is None and isinstance(main.get("gtin"), int):
            package = str(package_uuid(brand_id, main["gtin"]))
        if package:
            result["package_uuid"] = package
    instance = main.get("instance_uuid")
    if instance is None and tag_uid:
        instance = str(instance_uuid(tag_uid))
    if instance:
        result["instance_uuid"] = instance
    return result


# Field values ----------------------------------------------------------------

_BY_KEY = {
    name: {item.key: item for item in fields}
    for name, fields in (
        ("meta", META_FIELDS),
        ("main", MAIN_FIELDS),
        ("aux", AUX_FIELDS),
    )
}
_BY_NAME = {
    name: {item.name: item for item in fields}
    for name, fields in (
        ("meta", META_FIELDS),
        ("main", MAIN_FIELDS),
        ("aux", AUX_FIELDS),
    )
}
_ENUM_FIELDS = {"material_type": "material_type", "material_class": "material_class"}


def _enum_items(item: FieldDef) -> dict[int, str]:
    return ENUMS.get(item.name, {})


def _from_cbor(item: FieldDef, raw: Any) -> Any:
    """Readable value; raises ValueError for values of the wrong type."""
    kind = item.type
    if kind == "enum":
        if not isinstance(raw, int):
            raise ValueError
        return _enum_items(item).get(raw, raw)
    if kind == "enum_array":
        if not isinstance(raw, list) or not all(isinstance(x, int) for x in raw):
            raise ValueError
        return [_enum_items(item).get(x, x) for x in raw]
    if kind == "color_rgba":
        if not isinstance(raw, bytes) or len(raw) not in (3, 4):
            raise ValueError
        return "#" + raw.hex()
    if kind == "uuid":
        if not isinstance(raw, bytes) or len(raw) != 16:
            raise ValueError
        return str(uuid.UUID(bytes=raw))
    if kind == "string":
        if not isinstance(raw, str):
            raise ValueError
        return raw
    if kind == "bytes":
        if not isinstance(raw, bytes):
            raise ValueError
        return raw.hex()
    if kind in ("int", "timestamp"):
        if not isinstance(raw, int) or isinstance(raw, bool):
            raise ValueError
        return raw
    if kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            raise ValueError
        return raw
    if kind == "color_lab":
        if (
            not isinstance(raw, list)
            or len(raw) != 3
            or not all(isinstance(x, int | float) for x in raw)
        ):
            raise ValueError
        return raw
    return raw


def _compact(value: float) -> float | int:
    """Smallest float encoding within 0.1 % (half, else single precision)."""
    if math.isfinite(value) and value == int(value) and abs(value) < 2**53:
        return int(value)
    for fmt, tolerance in (("e", 1e-3), ("f", 1e-7)):
        try:
            packed = struct.unpack(fmt, struct.pack(fmt, value))[0]
        except OverflowError:
            continue
        if abs(packed - value) <= abs(value) * tolerance:
            return float(packed)
    return value


def _to_cbor(section: str, item: FieldDef, value: Any) -> Any:
    kind = item.type
    if kind in ("enum", "enum_array"):
        names = {name.lower(): key for key, name in _enum_items(item).items()}

        def one(entry: Any) -> int:
            if isinstance(entry, int) and not isinstance(entry, bool):
                return entry
            key = names.get(str(entry).lower())
            if key is None:
                raise TagError(f"{section}.{item.name}: unknown item {entry!r}")
            return key

        return [one(entry) for entry in value] if kind == "enum_array" else one(value)
    if kind == "color_rgba":
        match = re.fullmatch(r"#?([0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)", str(value))
        if not match:
            raise TagError(f"{section}.{item.name}: use #RRGGBB or #RRGGBBAA")
        return bytes.fromhex(match.group(1))
    if kind == "uuid":
        return uuid.UUID(str(value)).bytes
    if kind == "bytes":
        return bytes.fromhex(str(value))
    if kind == "string":
        text = str(value)
        if item.max_length and len(text.encode()) > item.max_length:
            raise TagError(f"{section}.{item.name}: at most {item.max_length} bytes")
        return text
    if kind in ("int", "timestamp"):
        return int(round(float(value)))
    if kind == "number":
        return _compact(float(value))
    if kind == "color_lab":
        return [_compact(float(entry)) for entry in value]
    return value


def _decode_map(section: str, raw: Any) -> Section:
    if not isinstance(raw, dict):
        raise TagError(f"The {section} section is not a CBOR map")
    result = Section()
    for key, value in raw.items():
        item = _BY_KEY[section].get(key) if isinstance(key, int) else None
        if item is None:
            result.unknown[key] = value
            continue
        try:
            result.values[item.name] = _from_cbor(item, value)
        except ValueError:
            result.unknown[key] = value
    return result


def encode_section(
    section: str,
    values: dict[str, Any],
    unknown: dict[int, Any] | None = None,
    indefinite: bool = True,
) -> bytes:
    """CBOR map of a section; unknown keys are kept as given."""
    items: list[tuple[int, Any]] = []
    for name, value in values.items():
        if value is None:
            continue
        item = _BY_NAME[section].get(name)
        if item is None:
            raise TagError(f"Unknown {section} field: {name}")
        items.append((item.key, _to_cbor(section, item, value)))
    items.extend((unknown or {}).items())
    items.sort(key=lambda pair: pair[0])
    body = b"".join(
        cbor2.dumps(key, canonical=True) + cbor2.dumps(value, canonical=True)
        for key, value in items
    )
    if indefinite:
        return b"\xbf" + body + b"\xff"
    return cbor2.dumps(dict(items), canonical=True)


def _read_cbor(data: bytes, offset: int, limit: int) -> tuple[Any, int]:
    """Decode one CBOR item at `offset`; returns it and its encoded length."""
    stream = io.BytesIO(data[offset:limit])
    try:
        value = cbor2.CBORDecoder(stream).decode()
    except (cbor2.CBORDecodeError, ValueError, EOFError) as exc:
        raise TagError(f"Invalid CBOR at payload offset {offset}") from exc
    return value, stream.tell()


# Tag memory ------------------------------------------------------------------


def _capability_container(data: bytes) -> tuple[int, int]:
    """CC length and data area size in bytes."""
    if len(data) < 4 or data[0] not in (0xE1, 0xE2):
        raise TagError("No NFC Forum Type 5 capability container (E1/E2)")
    if data[2] != 0:
        return 4, data[2] * 8
    if len(data) < 8:
        raise TagError("Truncated 8-byte capability container")
    return 8, int.from_bytes(data[6:8], "big") * 8


def _tlvs(data: bytes, start: int) -> list[tuple[int, int, int]]:
    """(type, value offset, value length) of the TLV blocks."""
    result = []
    position = start
    while position < len(data):
        kind = data[position]
        if kind == NULL_TLV:
            position += 1
            continue
        if kind == TERMINATOR_TLV:
            break
        if position + 1 >= len(data):
            raise TagError("Truncated TLV")
        length = data[position + 1]
        position += 2
        if length == 0xFF:
            length = int.from_bytes(data[position : position + 2], "big")
            position += 2
        if position + length > len(data):
            raise TagError("TLV exceeds the tag memory")
        result.append((kind, position, length))
        position += length
    return result


def _records(message: bytes) -> list[tuple[int, bytes, bytes]]:
    """(TNF, type, payload) of the NDEF records."""
    records = []
    position = 0
    while position < len(message):
        header = message[position]
        tnf = header & 0x07
        if header & 0x20:
            raise TagError("Chunked NDEF records are not supported")
        short, has_id = header & 0x10, header & 0x08
        position += 1
        type_length = message[position]
        position += 1
        if short:
            payload_length = message[position]
            position += 1
        else:
            payload_length = int.from_bytes(message[position : position + 4], "big")
            position += 4
        id_length = 0
        if has_id:
            id_length = message[position]
            position += 1
        kind = message[position : position + type_length]
        position += type_length + id_length
        payload = message[position : position + payload_length]
        if len(payload) != payload_length:
            raise TagError("Truncated NDEF record")
        records.append((tnf, kind, payload))
        position += payload_length
        if header & 0x40:  # message end
            break
    return records


URI_PREFIXES = (
    "",
    "http://www.",
    "https://www.",
    "http://",
    "https://",
    "tel:",
    "mailto:",
)


def _uri(payload: bytes) -> str | None:
    if not payload:
        return None
    prefix = URI_PREFIXES[payload[0]] if payload[0] < len(URI_PREFIXES) else ""
    return prefix + payload[1:].decode(errors="replace")


def decode(data: bytes) -> TagContent:
    """Parse a tag image (Capability Container first)."""
    cc_length, capacity = _capability_container(data)
    payload = None
    uris: list[str] = []
    for kind, offset, length in _tlvs(data, cc_length):
        if kind != NDEF_TLV:
            continue
        for tnf, record_type, record in _records(data[offset : offset + length]):
            if tnf == TNF_MEDIA and record_type == MIME_TYPE.encode():
                payload = record
            elif tnf == 0x01 and record_type == b"U":
                uri = _uri(record)
                if uri:
                    uris.append(uri)
        if payload is not None:
            break
    if payload is None:
        raise TagError("No OpenPrintTag record on the tag")
    return decode_payload(payload, capacity, uris)


def decode_payload(
    payload: bytes, capacity: int = 0, uris: list[str] | None = None
) -> TagContent:
    raw_meta, meta_length = _read_cbor(payload, 0, len(payload))
    meta = _decode_map("meta", raw_meta)
    end = len(payload)
    main_offset = meta.values.get("main_region_offset", meta_length)
    aux_offset = meta.values.get("aux_region_offset")
    starts = sorted(
        offset for offset in (main_offset, aux_offset) if offset is not None
    )

    def region(offset: int, size: int | None) -> int:
        if size is not None:
            return min(end, offset + size)
        following = [start for start in starts if start > offset]
        return following[0] if following else end

    for offset in starts:
        if not 0 <= offset < end:
            raise TagError("A region starts outside the payload")
    main_end = region(main_offset, meta.values.get("main_region_size"))
    raw_main, main_used = _read_cbor(payload, main_offset, main_end)
    regions = {
        "meta": Region(0, meta_length, meta_length),
        "main": Region(main_offset, main_end - main_offset, main_used),
    }
    aux = None
    if aux_offset is not None:
        aux_end = region(aux_offset, meta.values.get("aux_region_size"))
        raw_aux, aux_used = _read_cbor(payload, aux_offset, aux_end)
        aux = _decode_map("aux", raw_aux)
        regions["aux"] = Region(aux_offset, aux_end - aux_offset, aux_used)
    return TagContent(
        meta=meta,
        main=_decode_map("main", raw_main),
        aux=aux,
        regions=regions,
        capacity=capacity,
        uris=uris or [],
    )


def _length_bytes(length: int, short_limit: int) -> int:
    return 1 if length < short_limit else (3 if short_limit == 255 else 4)


def encode(
    main: dict[str, Any],
    aux: dict[str, Any] | None = None,
    capacity: int = DEFAULT_CAPACITY,
) -> bytes:
    """A complete tag image of `capacity` bytes (multiple of 8, CC included)."""
    if capacity % 8 or not 64 <= capacity <= 2040:
        raise TagError("Capacity must be a multiple of 8 between 64 and 2040")
    main_bytes = encode_section("main", main)
    aux_bytes = encode_section("aux", aux or {})
    if len(main_bytes) > MAX_SECTION:
        raise TagError(f"Main section is {len(main_bytes)} bytes (max {MAX_SECTION})")
    mime = MIME_TYPE.encode()
    cc = bytes([0xE1, 0x40, capacity // 8, 0x00])
    # Payload size so that CC + TLV + record + terminator fill the capacity.
    payload_size = 0
    for _ in range(3):
        record_header = 2 + _length_bytes(payload_size, 256) + len(mime)
        record_length = record_header + payload_size
        tlv_header = 1 + _length_bytes(record_length, 255)
        payload_size = capacity - len(cc) - tlv_header - record_header - 1
    record_header = 2 + _length_bytes(payload_size, 256) + len(mime)
    payload_start = (
        len(cc) + 1 + _length_bytes(record_header + payload_size, 255) + record_header
    )
    # Auxiliary region: the last blocks of the payload, aligned to tag blocks;
    # shrunk towards MIN_AUX_SIZE when the main section needs the room.
    payload_end = payload_start + payload_size
    aux_start = (payload_end - AUX_SIZE) // BLOCK * BLOCK
    for _ in range(2):
        meta_bytes = encode_section(
            "meta", {"aux_region_offset": aux_start - payload_start}, indefinite=False
        )
        needed = payload_start + len(meta_bytes) + len(main_bytes)
        if needed > aux_start:
            aux_start = (needed + BLOCK - 1) // BLOCK * BLOCK
    aux_offset = aux_start - payload_start
    meta_bytes = encode_section(
        "meta", {"aux_region_offset": aux_offset}, indefinite=False
    )
    main_room = aux_offset - len(meta_bytes)
    if payload_end - aux_start < MIN_AUX_SIZE or len(main_bytes) > main_room:
        raise TagError(
            f"The data needs {len(main_bytes)} bytes and does not fit a "
            f"{capacity}-byte tag"
        )
    if len(aux_bytes) > payload_size - aux_offset:
        raise TagError("The auxiliary data does not fit")
    payload = bytearray(payload_size)
    payload[: len(meta_bytes)] = meta_bytes
    payload[len(meta_bytes) : len(meta_bytes) + len(main_bytes)] = main_bytes
    payload[aux_offset : aux_offset + len(aux_bytes)] = aux_bytes
    short = payload_size < 256
    record = bytes([0xC0 | (0x10 if short else 0) | TNF_MEDIA, len(mime)])
    record += bytes([payload_size]) if short else payload_size.to_bytes(4, "big")
    record += mime + bytes(payload)
    tlv = bytes([NDEF_TLV])
    tlv += (
        bytes([len(record)])
        if len(record) < 255
        else b"\xff" + len(record).to_bytes(2, "big")
    )
    image = cc + tlv + record + bytes([TERMINATOR_TLV])
    if len(image) != capacity:  # pragma: no cover - layout invariant
        raise TagError("Internal layout error")
    return image


# Hex dumps -------------------------------------------------------------------


def parse_dump(content: bytes) -> bytes:
    """Raw image, or a text dump with hex bytes (e.g. Flipper `Data Content:`)."""
    if content[:1] in (b"\xe1", b"\xe2"):
        return content
    try:
        text = content.decode()
    except UnicodeDecodeError:
        raise TagError("Unknown dump format") from None
    match = re.search(r"Data Content:\s*([0-9A-Fa-f ]+)", text)
    candidate = match.group(1) if match else text
    hex_text = re.sub(r"\s+", "", candidate)
    if not re.fullmatch(r"(?:[0-9A-Fa-f]{2})+", hex_text):
        raise TagError("Unknown dump format: expected a binary or hex dump")
    return bytes.fromhex(hex_text)

"""NFC Forum tag memory: capability containers, TLV blocks and NDEF records.

Shared by the tag formats (OpenPrintTag, OpenSpool, ...), which only know
their record payload. Two memory layouts are recognised:

- Type 5 (ISO 15693, e.g. ICODE SLIX2): the capability container (CC, magic
  E1/E2) is block 0; the data area follows it.
- Type 2 (ISO 14443A, e.g. NTAG213/215/216): pages 0-2 hold UID and lock bytes,
  page 3 the one-time-programmable CC (E1), page 4 starts the data area. The
  pages after the data area (dynamic lock, configuration) are never written.

Memory images are read from block/page 0 as the reader returns them. Dumps may
be binary, hex text, or Flipper `.nfc` files (`Data Content:` for NFC-V,
`Page N:` lines for NTAG).
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.core.exceptions import DomainError

ContainerKind = Literal["type2", "type5"]
NDEF_TLV, NULL_TLV, TERMINATOR_TLV = 0x03, 0x00, 0xFE
TNF_WELL_KNOWN, TNF_MEDIA = 0x01, 0x02
TYPE2_CC_OFFSET = 12
TYPE2_DATA_OFFSET = 16
BLOCK = 4


class TagError(DomainError):
    def __init__(self, detail: str):
        super().__init__(status_code=422, detail=detail)


@dataclass(frozen=True)
class Container:
    kind: ContainerKind
    # Byte offset and size of the data area (TLV blocks).
    data_offset: int
    data_size: int


@dataclass(frozen=True)
class Record:
    tnf: int
    type: bytes
    payload: bytes


def type5_container(memory: bytes) -> Container:
    if len(memory) < 4 or memory[0] not in (0xE1, 0xE2):
        raise TagError("No NFC Forum Type 5 capability container (E1/E2)")
    if memory[2] != 0:
        return Container("type5", 4, memory[2] * 8)
    if len(memory) < 8:
        raise TagError("Truncated 8-byte capability container")
    return Container("type5", 8, int.from_bytes(memory[6:8], "big") * 8)


def type2_container(memory: bytes) -> Container:
    if len(memory) < TYPE2_DATA_OFFSET or memory[TYPE2_CC_OFFSET] != 0xE1:
        raise TagError("No NFC Forum Type 2 capability container (page 3)")
    return Container("type2", TYPE2_DATA_OFFSET, memory[TYPE2_CC_OFFSET + 2] * 8)


def container(memory: bytes, kind: ContainerKind | None = None) -> Container:
    """The memory's container; `kind` restricts detection (known tag family)."""
    if kind == "type2":
        return type2_container(memory)
    if kind == "type5":
        return type5_container(memory)
    if memory[:1] in (b"\xe1", b"\xe2"):
        return type5_container(memory)
    if len(memory) >= TYPE2_DATA_OFFSET and memory[TYPE2_CC_OFFSET] == 0xE1:
        return type2_container(memory)
    raise TagError("No NFC Forum capability container (not NDEF formatted)")


def tlvs(data: bytes, start: int, end: int | None = None) -> list[tuple[int, int, int]]:
    """(type, value offset, value length) of the TLV blocks."""
    limit = len(data) if end is None else min(end, len(data))
    result = []
    position = start
    while position < limit:
        kind = data[position]
        if kind == NULL_TLV:
            position += 1
            continue
        if kind == TERMINATOR_TLV:
            break
        if position + 1 >= limit:
            raise TagError("Truncated TLV")
        length = data[position + 1]
        position += 2
        if length == 0xFF:
            length = int.from_bytes(data[position : position + 2], "big")
            position += 2
        if position + length > limit:
            raise TagError("TLV exceeds the tag memory")
        result.append((kind, position, length))
        position += length
    return result


def records(message: bytes) -> list[Record]:
    """Records of an NDEF message (chunked records are not supported)."""
    result = []
    position = 0
    try:
        while position < len(message):
            header = message[position]
            if header & 0x20:
                raise TagError("Chunked NDEF records are not supported")
            short, has_id = header & 0x10, header & 0x08
            type_length = message[position + 1]
            position += 2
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
            result.append(Record(header & 0x07, kind, payload))
            position += payload_length
            if header & 0x40:  # message end
                break
    except IndexError:
        raise TagError("Truncated NDEF record") from None
    return result


def message(memory: bytes, area: Container) -> list[Record]:
    """Records of the first NDEF message; empty for an empty data area."""
    end = area.data_offset + area.data_size
    for kind, offset, length in tlvs(memory, area.data_offset, end):
        if kind == NDEF_TLV:
            return records(memory[offset : offset + length])
    return []


URI_PREFIXES = (
    "",
    "http://www.",
    "https://www.",
    "http://",
    "https://",
    "tel:",
    "mailto:",
)


def uri(record: Record) -> str | None:
    """URI of a well-known `U` record."""
    if record.tnf != TNF_WELL_KNOWN or record.type != b"U" or not record.payload:
        return None
    code = record.payload[0]
    prefix = URI_PREFIXES[code] if code < len(URI_PREFIXES) else ""
    return prefix + record.payload[1:].decode(errors="replace")


# Encoding --------------------------------------------------------------------


def record_header_size(type_length: int, payload_length: int) -> int:
    return 3 + type_length + (0 if payload_length < 256 else 3)


def encode_record(record: Record) -> bytes:
    """A single-record message (message begin and end set)."""
    short = len(record.payload) < 256
    header = 0xC0 | (0x10 if short else 0) | record.tnf
    length = (
        bytes([len(record.payload)])
        if short
        else len(record.payload).to_bytes(4, "big")
    )
    return bytes([header, len(record.type)]) + length + record.type + record.payload


def tlv_header_size(length: int) -> int:
    return 2 if length < 255 else 4


def encode_tlv(message_bytes: bytes) -> bytes:
    """NDEF TLV with the message, followed by the terminator TLV."""
    length = len(message_bytes)
    head = (
        bytes([NDEF_TLV, length])
        if length < 255
        else bytes([NDEF_TLV, 0xFF]) + length.to_bytes(2, "big")
    )
    return head + message_bytes + bytes([TERMINATOR_TLV])


def type5_cc(capacity: int) -> bytes:
    """4-byte Type 5 CC as the OpenPrintTag reference tools write it."""
    return bytes([0xE1, 0x40, capacity // 8, 0x00])


def pad_blocks(data: bytes, block: int = BLOCK) -> bytes:
    return data + bytes(-len(data) % block)


# Dumps -----------------------------------------------------------------------


def parse_dump(content: bytes) -> bytes:
    """Raw image, or a text dump with hex bytes (Flipper NFC files included)."""
    if content[:1] in (b"\xe1", b"\xe2"):
        return content
    try:
        text = content.decode()
    except UnicodeDecodeError:
        text = None
    if text is not None:
        pages = re.findall(r"^Page (\d+):\s*([0-9A-Fa-f ]+)$", text, re.MULTILINE)
        if pages:
            ordered = sorted((int(number), data) for number, data in pages)
            candidate = "".join(data for _, data in ordered)
        else:
            match = re.search(r"Data Content:\s*([0-9A-Fa-f ]+)", text)
            candidate = match.group(1) if match else text
        hex_text = re.sub(r"\s+", "", candidate)
        if re.fullmatch(r"(?:[0-9A-Fa-f]{2})+", hex_text):
            return bytes.fromhex(hex_text)
    if len(content) >= TYPE2_DATA_OFFSET and content[TYPE2_CC_OFFSET] == 0xE1:
        return content
    raise TagError("Unknown dump format: expected a binary or hex dump")

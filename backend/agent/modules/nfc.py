"""NFC tags on a PC/SC reader (e.g. HID OMNIKEY 5422): read and write memory.

Uses the PC/SC storage-card commands (GET DATA for the UID, READ BINARY and
UPDATE BINARY per block), which contactless readers map to ISO 15693 (NFC-V,
e.g. ICODE SLIX2 for OpenPrintTag) and NFC-A Type 2 tags. The memory format is
left to the backend; writes only touch blocks whose content changes and can be
bound to the expected tag UID.

Events: `nfc.tag` when a tag is placed (`present: true`, UID) or removed.
"""

import asyncio
import re
from collections.abc import Callable

from pydantic import Field, JsonValue

from agent import pcsc
from agent.modules.base import Emitter, ModuleContext, Payload
from agent.schemas import StrictModel

ACTIONS = frozenset({"nfc.info", "nfc.read", "nfc.write"})
GET_UID = bytes.fromhex("FFCA000000")
CONTACTLESS = re.compile(r"CL\b|contactless|PICC", re.IGNORECASE)
MAX_WRITE_BYTES = 8192


class NfcConfig(StrictModel):
    # Part of the reader name; empty picks the first contactless reader.
    reader: str = Field(default="", max_length=256)
    block_size: int = Field(default=4, ge=1, le=32)
    # Reading stops at the first unreadable block or here.
    max_blocks: int = Field(default=256, ge=1, le=256)
    # Tag presence check for `nfc.tag` events; 0 disables events.
    poll_interval: float = Field(default=0.5, ge=0, le=60)


class TagIO:
    """Block access to the tag on a connected reader (synchronous)."""

    def __init__(self, transmit: Callable[[bytes], pcsc.Response], block_size: int):
        self.transmit = transmit
        self.block_size = block_size

    def uid(self) -> str:
        response = self.transmit(GET_UID)
        if not response.ok:
            raise ValueError(f"Reader returned no UID (SW {response.sw:04X})")
        data = response.data
        # Readers report ISO 15693 UIDs LSB first; the specification and
        # OpenPrintTag use MSB first (E0 ...).
        if len(data) == 8 and data[-1] == 0xE0:
            data = data[::-1]
        return data.hex().upper()

    def read_block(self, block: int) -> bytes | None:
        response = self.transmit(bytes([0xFF, 0xB0, 0x00, block, self.block_size]))
        if not response.ok or len(response.data) < self.block_size:
            return None
        return response.data[: self.block_size]

    def read(self, max_blocks: int) -> bytes:
        memory = bytearray()
        for block in range(max_blocks):
            data = self.read_block(block)
            if data is None:
                break
            memory += data
        return bytes(memory)

    def write_block(self, block: int, data: bytes) -> None:
        response = self.transmit(bytes([0xFF, 0xD6, 0x00, block, len(data)]) + data)
        if not response.ok:
            raise ValueError(
                f"Writing block {block} failed (SW {response.sw:04X}); "
                "the block may be locked"
            )


class NfcModule:
    def __init__(self, context: ModuleContext, options: dict[str, object]):
        self.context = context
        self.config = NfcConfig.model_validate(options)
        # One tag operation at a time (presence polling included).
        self.lock = asyncio.Lock()

    # Reader access (blocking, run in a thread) -------------------------------

    def _reader(self, context: pcsc.Context) -> str:
        readers = context.readers()
        if self.config.reader:
            matches = [name for name in readers if self.config.reader in name]
        else:
            matches = [name for name in readers if CONTACTLESS.search(name)] or readers
        if not matches:
            raise ValueError("No matching PC/SC reader connected")
        return matches[0]

    def _with_tag(self, operation: Callable[[TagIO, pcsc.Card], Payload]) -> Payload:
        with pcsc.Context() as context:
            reader = self._reader(context)
            with context.connect(reader) as card:
                result = operation(TagIO(card.transmit, self.config.block_size), card)
                result["reader"] = reader
                return result

    def _info(self) -> Payload:
        with pcsc.Context() as context:
            readers = context.readers()
            try:
                selected: str | None = self._reader(context)
            except ValueError:
                selected = None
        return {"readers": list(readers), "selected": selected}

    def _read(self) -> Payload:
        def operation(tag: TagIO, card: pcsc.Card) -> Payload:
            # Empty memory (e.g. MIFARE Classic without authentication) is
            # returned with the ATR, so the backend can name the tag type.
            memory = tag.read(self.config.max_blocks)
            return {
                "uid": tag.uid(),
                "atr": card.atr().hex().upper(),
                "block_size": tag.block_size,
                "memory": memory.hex(),
            }

        return self._with_tag(operation)

    def _write(self, data: bytes, start_block: int, expect_uid: str | None) -> Payload:
        def operation(tag: TagIO, _card: pcsc.Card) -> Payload:
            return write_blocks(tag, data, start_block, expect_uid)

        return self._with_tag(operation)

    def _present(self) -> str | None:
        try:
            with pcsc.Context() as context:
                with context.connect(self._reader(context)) as card:
                    return TagIO(card.transmit, self.config.block_size).uid()
        except pcsc.PcscError, ValueError:
            return None

    # Module contract ----------------------------------------------------------

    async def run(self, emit: Emitter) -> None:
        self.context.logger.info("NFC module started")
        last: str | None = None
        try:
            while self.config.poll_interval:
                async with self.lock:
                    uid = await asyncio.to_thread(self._present)
                if uid != last:
                    await emit(
                        "event",
                        "nfc.tag",
                        {"present": uid is not None, "uid": uid or last},
                    )
                    last = uid
                await asyncio.sleep(self.config.poll_interval)
            await asyncio.Event().wait()
        finally:
            self.context.logger.info("NFC module stopped")

    async def execute(self, topic: str, payload: Payload) -> Payload:
        """Expected failures (no tag, locked block) are returned as `error`."""
        if topic not in ACTIONS:
            raise ValueError("Unsupported NFC action")
        try:
            if topic == "nfc.info":
                return await asyncio.to_thread(self._info)
            async with self.lock:
                if topic == "nfc.read":
                    return await asyncio.to_thread(self._read)
                data, start, expect = parse_write(payload, self.config.block_size)
                return await asyncio.to_thread(self._write, data, start, expect)
        except (pcsc.PcscError, ValueError) as exc:
            return {"error": str(exc)[:300]}


def parse_write(payload: Payload, block_size: int) -> tuple[bytes, int, str | None]:
    raw = payload.get("data")
    if not isinstance(raw, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", raw):
        raise ValueError("data must be hex")
    data = bytes.fromhex(raw)
    if len(data) > MAX_WRITE_BYTES or len(data) % block_size:
        raise ValueError(f"data must be whole {block_size}-byte blocks")
    start = payload.get("start_block", 0)
    if not isinstance(start, int) or isinstance(start, bool) or not 0 <= start < 256:
        raise ValueError("start_block must be 0-255")
    if start + len(data) // block_size > 256:
        raise ValueError("data exceeds the addressable blocks")
    expect = payload.get("expect_uid")
    if expect is not None and not isinstance(expect, str):
        raise ValueError("expect_uid must be a string")
    return data, start, expect.upper() if expect else None


def write_blocks(
    tag: TagIO, data: bytes, start_block: int, expect_uid: str | None
) -> Payload:
    """Write the blocks that differ; returns the UID and the written blocks."""
    uid = tag.uid()
    if expect_uid and uid != expect_uid:
        raise ValueError(f"A different tag is on the reader ({uid})")
    size = tag.block_size
    written: list[JsonValue] = []
    for index in range(len(data) // size):
        block = start_block + index
        wanted = data[index * size : (index + 1) * size]
        if tag.read_block(block) == wanted:
            continue
        tag.write_block(block, wanted)
        if tag.read_block(block) != wanted:
            raise ValueError(f"Block {block} did not verify after writing")
        written.append(block)
    return {"uid": uid, "written_blocks": written}

"""Agent module `nfc` against a simulated PC/SC tag."""

import pytest

from agent import pcsc
from agent.modules import builtin_modules
from agent.modules import nfc as nfc_module
from agent.modules.nfc import NfcConfig, NfcModule, TagIO, parse_write, write_blocks

pytestmark = pytest.mark.anyio
UID_MSB = "E0040108662F6FBC"


class FakeTag:
    """ICODE-like tag: 4-byte blocks, optional locked blocks."""

    def __init__(self, blocks: int = 80, locked: set[int] | None = None):
        self.memory = bytearray(blocks * 4)
        self.locked = locked or set()
        self.writes: list[int] = []

    def transmit(self, apdu: bytes) -> pcsc.Response:
        if apdu == nfc_module.GET_UID:
            # Readers report ISO 15693 UIDs LSB first.
            return pcsc.Response(bytes.fromhex(UID_MSB)[::-1], 0x9000)
        block = apdu[3]
        if apdu[:2] == b"\xff\xb0":
            if block * 4 >= len(self.memory):
                return pcsc.Response(b"", 0x6A82)
            return pcsc.Response(bytes(self.memory[block * 4 : block * 4 + 4]), 0x9000)
        if apdu[:2] == b"\xff\xd6":
            if block in self.locked:
                return pcsc.Response(b"", 0x6982)
            self.memory[block * 4 : block * 4 + 4] = apdu[5:9]
            self.writes.append(block)
            return pcsc.Response(b"", 0x9000)
        return pcsc.Response(b"", 0x6D00)


def test_registered_with_actions():
    assert builtin_modules()["nfc"].actions == {"nfc.info", "nfc.read", "nfc.write"}


def test_uid_read_and_diff_write():
    tag = FakeTag()
    io = TagIO(tag.transmit, 4)
    assert io.uid() == UID_MSB
    assert len(io.read(256)) == 320  # stops at the first unreadable block
    data = bytes(8) + b"\x01\x02\x03\x04" + bytes(4)
    result = write_blocks(io, data, 0, UID_MSB.lower().upper())
    # Blocks 0, 1 and 3 already match: only block 2 is written.
    assert result == {"uid": UID_MSB, "written_blocks": [2]} and tag.writes == [2]
    assert write_blocks(io, data, 0, None)["written_blocks"] == []
    with pytest.raises(ValueError, match="different tag"):
        write_blocks(io, data, 0, "E004010800000000")
    locked = FakeTag(locked={5})
    with pytest.raises(ValueError, match="block 5"):
        write_blocks(TagIO(locked.transmit, 4), b"\x01" * 24, 0, None)


def test_parse_write_validation():
    assert parse_write({"data": "00112233", "expect_uid": "e0aa"}, 4) == (
        bytes.fromhex("00112233"),
        0,
        "E0AA",
    )
    for payload in (
        {"data": "zz"},
        {"data": "001122"},
        {"data": "00112233", "start_block": 256},
        {"data": "00112233", "start_block": True},
        {"data": "00" * 8, "start_block": 255},
    ):
        with pytest.raises(ValueError):
            parse_write(payload, 4)


class FakeCard:
    def __init__(self, tag: FakeTag):
        self.tag = tag

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def transmit(self, apdu):
        return self.tag.transmit(apdu)

    def atr(self):
        return bytes.fromhex("3B8F8001804F0CA0000003060B00140000000077")


class FakeContext:
    readers_list = [
        "OMNIKEY 5422 Smartcard Reader 01 00",
        "OMNIKEY 5422CL Smartcard Reader 00 00",
    ]
    tag: FakeTag | None = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def readers(self):
        return list(self.readers_list)

    def connect(self, reader):
        if self.tag is None:
            raise pcsc.PcscError(pcsc.NO_SMARTCARD, "SCardConnect")
        assert "CL" in reader  # the contactless reader is picked
        return FakeCard(self.tag)


@pytest.fixture
def fake_pcsc(monkeypatch):
    FakeContext.tag = FakeTag()
    monkeypatch.setattr(pcsc, "Context", FakeContext)
    return FakeContext


async def test_module_commands(fake_pcsc):
    module = NfcModule(context=_context(), options={"poll_interval": 0})
    info = await module.execute("nfc.info", {})
    assert info["selected"] == "OMNIKEY 5422CL Smartcard Reader 00 00"
    read = await module.execute("nfc.read", {})
    assert read["uid"] == UID_MSB and len(read["memory"]) == 640
    assert read["reader"].startswith("OMNIKEY 5422CL")
    written = await module.execute(
        "nfc.write", {"data": "E1402700", "expect_uid": UID_MSB}
    )
    assert written["written_blocks"] == [0]
    assert fake_pcsc.tag.memory[:4] == bytes.fromhex("E1402700")
    # Expected failures come back as `error` instead of an exception.
    fake_pcsc.tag = None
    assert await module.execute("nfc.read", {}) == {"error": "No tag on the reader"}
    assert "hex" in (await module.execute("nfc.write", {"data": "x"}))["error"]
    with pytest.raises(ValueError):
        await module.execute("nfc.unknown", {})


async def test_presence_events(fake_pcsc):
    import asyncio

    module = NfcModule(context=_context(), options={"poll_interval": 0.01})
    events = []

    async def emit(kind, topic, payload):
        events.append((kind, topic, payload))
        if len(events) == 1:
            fake_pcsc.tag = None
        if len(events) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await module.run(emit)
    assert events == [
        ("event", "nfc.tag", {"present": True, "uid": UID_MSB}),
        ("event", "nfc.tag", {"present": False, "uid": UID_MSB}),
    ]


def test_reader_name_filter(fake_pcsc):
    module = NfcModule(
        context=_context(), options={"reader": "5422 Smartcard Reader 01"}
    )
    assert module._reader(fake_pcsc()) == "OMNIKEY 5422 Smartcard Reader 01 00"
    with pytest.raises(ValueError):
        NfcModule(context=_context(), options={"reader": "missing"})._reader(
            fake_pcsc()
        )
    assert NfcConfig().reader == ""


def _context():
    import logging

    from agent.modules.base import ModuleContext

    class Cache:
        pass

    return ModuleContext(
        instance=None,
        cache=Cache(),  # type: ignore[arg-type]
        logger=logging.LoggerAdapter(logging.getLogger("test"), {}),
    )

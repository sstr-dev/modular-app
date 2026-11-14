"""Minimal PC/SC client over ctypes (pcsc-lite on Linux, WinSCard, macOS).

Only what NFC tag access needs: list readers, connect to the card on a reader
and exchange APDUs. Calls block; run them in a worker thread. On Linux the
pcscd service must run (packages pcsclite and ccid).
"""

import ctypes
import ctypes.util
import sys
from dataclasses import dataclass

SCOPE_SYSTEM = 2 if sys.platform.startswith("linux") else 0
SHARE_SHARED = 2
PROTOCOL_T0, PROTOCOL_T1 = 1, 2
LEAVE_CARD = 0
MAX_ATR = 33

NO_SMARTCARD = 0x8010000C
REMOVED_CARD = 0x80100069
NO_READERS = 0x8010002E
UNRESPONSIVE_CARD = 0x80100066
NO_SERVICE = 0x8010001D
MESSAGES = {
    NO_SMARTCARD: "No tag on the reader",
    REMOVED_CARD: "The tag was removed",
    NO_READERS: "No PC/SC reader connected",
    UNRESPONSIVE_CARD: "The tag does not respond",
    NO_SERVICE: "The PC/SC service (pcscd) is not running",
}


class PcscError(Exception):
    def __init__(self, code: int, call: str):
        self.code = code & 0xFFFFFFFF
        super().__init__(MESSAGES.get(self.code, f"{call} failed (0x{self.code:08X})"))


if sys.platform == "win32":  # pragma: no cover - platform specific
    DWORD = ctypes.c_uint32
    _NAMES = {
        "list": "SCardListReadersA",
        "connect": "SCardConnectA",
        "status": "SCardStatusA",
    }
    _LIBRARY = "winscard"
elif sys.platform == "darwin":  # pragma: no cover - platform specific
    DWORD = ctypes.c_uint32
    _NAMES = {
        "list": "SCardListReaders",
        "connect": "SCardConnect",
        "status": "SCardStatus",
    }
    _LIBRARY = "/System/Library/Frameworks/PCSC.framework/PCSC"
else:
    # pcsc-lite uses unsigned long for DWORD (8 bytes on 64-bit Linux).
    DWORD = ctypes.c_ulong
    _NAMES = {
        "list": "SCardListReaders",
        "connect": "SCardConnect",
        "status": "SCardStatus",
    }
    _LIBRARY = "pcsclite"

HANDLE = (
    ctypes.c_size_t
    if sys.platform == "win32"
    else ctypes.c_int32
    if sys.platform == "darwin"
    else ctypes.c_long
)


class IoRequest(ctypes.Structure):
    _fields_ = [("protocol", DWORD), ("length", DWORD)]


_lib: ctypes.CDLL | None = None


def library() -> ctypes.CDLL:
    global _lib
    if _lib is None:
        if sys.platform == "win32":  # pragma: no cover
            _lib = ctypes.WinDLL(_LIBRARY)  # type: ignore[attr-defined]
        else:
            path = ctypes.util.find_library(_LIBRARY) or (
                _LIBRARY if "/" in _LIBRARY else "libpcsclite.so.1"
            )
            try:
                _lib = ctypes.CDLL(path)
            except OSError as exc:
                raise PcscError(NO_SERVICE, "load") from exc
    return _lib


def _check(code: int, call: str) -> None:
    if code & 0xFFFFFFFF:
        raise PcscError(code, call)


@dataclass
class Response:
    data: bytes
    sw: int

    @property
    def ok(self) -> bool:
        return self.sw == 0x9000


class Card:
    """Connection to the card on one reader; use as a context manager."""

    def __init__(self, context: Context, reader: str):
        self.context = context
        self.reader = reader
        self.handle = HANDLE()
        self.protocol = DWORD()

    def __enter__(self) -> Card:
        lib = library()
        _check(
            getattr(lib, _NAMES["connect"])(
                self.context.handle,
                self.reader.encode(),
                DWORD(SHARE_SHARED),
                DWORD(PROTOCOL_T0 | PROTOCOL_T1),
                ctypes.byref(self.handle),
                ctypes.byref(self.protocol),
            ),
            "SCardConnect",
        )
        return self

    def __exit__(self, *_exc: object) -> None:
        library().SCardDisconnect(self.handle, DWORD(LEAVE_CARD))

    def atr(self) -> bytes:
        name = ctypes.create_string_buffer(256)
        name_length = DWORD(256)
        state, protocol = DWORD(), DWORD()
        atr = (ctypes.c_ubyte * MAX_ATR)()
        atr_length = DWORD(MAX_ATR)
        _check(
            getattr(library(), _NAMES["status"])(
                self.handle,
                name,
                ctypes.byref(name_length),
                ctypes.byref(state),
                ctypes.byref(protocol),
                atr,
                ctypes.byref(atr_length),
            ),
            "SCardStatus",
        )
        return bytes(atr[: atr_length.value])

    def transmit(self, apdu: bytes) -> Response:
        request = IoRequest(self.protocol.value, ctypes.sizeof(IoRequest))
        buffer = (ctypes.c_ubyte * 258)()
        length = DWORD(len(buffer))
        _check(
            library().SCardTransmit(
                self.handle,
                ctypes.byref(request),
                apdu,
                DWORD(len(apdu)),
                None,
                buffer,
                ctypes.byref(length),
            ),
            "SCardTransmit",
        )
        raw = bytes(buffer[: length.value])
        if len(raw) < 2:
            raise PcscError(UNRESPONSIVE_CARD, "SCardTransmit")
        return Response(raw[:-2], int.from_bytes(raw[-2:], "big"))


class Context:
    def __init__(self) -> None:
        self.handle = HANDLE()

    def __enter__(self) -> Context:
        _check(
            library().SCardEstablishContext(
                DWORD(SCOPE_SYSTEM), None, None, ctypes.byref(self.handle)
            ),
            "SCardEstablishContext",
        )
        return self

    def __exit__(self, *_exc: object) -> None:
        library().SCardReleaseContext(self.handle)

    def readers(self) -> list[str]:
        lib = library()
        function = getattr(lib, _NAMES["list"])
        length = DWORD()
        code = function(self.handle, None, None, ctypes.byref(length))
        if code & 0xFFFFFFFF == NO_READERS:
            return []
        _check(code, "SCardListReaders")
        buffer = ctypes.create_string_buffer(length.value)
        code = function(self.handle, None, buffer, ctypes.byref(length))
        if code & 0xFFFFFFFF == NO_READERS:
            return []
        _check(code, "SCardListReaders")
        return [
            name.decode(errors="replace")
            for name in buffer.raw[: length.value].split(b"\0")
            if name
        ]

    def connect(self, reader: str) -> Card:
        return Card(self, reader)

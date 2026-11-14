"""Agent-side .bgcode metadata for prints not sent by the app (PrusaLink)."""

import asyncio
import logging
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from agent.bgcode import read_metadata
from agent.modules.octoprint import OctoPrintModule
from agent.modules.prusalink import PrusaLinkModule
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.printers.files import service as print_files
from app.modules.printers.history.tracking import record_state
from app.modules.printers.inventory import usage
from app.modules.printers.models import Printer, PrintFile, PrintJob
from app.modules.printers.wire import PrinterMessage, PrinterState
from tests.modules.printers.test_http_drivers import FakeHttp, build
from tests.modules.printers.test_print_files import BGCODE, bgcode

pytestmark = pytest.mark.anyio

INDX = bgcode(
    [
        (0, 0, b"Producer=PrusaSlicer 2.9.0\n"),
        (
            3,
            0,
            b"printer_model=COREONEINDX\nfilament_type=PLA;PLA;PETG\n"
            b"nozzle_diameter=0.4,0.4,0.4\nunrelated_key=x\n",
        ),
        (5, 0, b"\x89PNG" + b"\x00" * 5000),
        (
            4,
            0,
            b"filament used [mm]=100.0, 0.0, 300.0\n"
            b"filament used [g]=0.30, 0.00, 0.90\n",
        ),
        (2, 1, b"filament_colour=#FF0000;#00FF00;#0000FF\n"),
        (1, 0, b"G28\n" * 100),
    ]
)


async def chunks(data: bytes, size: int = 7, seen: list | None = None):
    for start in range(0, len(data), size):
        if seen is not None:
            seen.append(start)
        yield data[start : start + size]


async def test_stream_reader_stops_before_gcode():
    seen: list[int] = []
    values = await read_metadata(chunks(INDX, seen=seen))
    assert values == {
        "producer": "PrusaSlicer 2.9.0",
        "printer_model": "COREONEINDX",
        "filament_type": "PLA;PLA;PETG",
        "nozzle_diameter": "0.4,0.4,0.4",
        "filament used [mm]": "100.0, 0.0, 300.0",
        "filament used [g]": "0.30, 0.00, 0.90",
        "filament_colour": "#FF0000;#00FF00;#0000FF",
    }
    # The G-code block (400 bytes at the end) is never requested completely.
    assert max(seen) < len(INDX) - 300
    assert (await read_metadata(chunks(BGCODE, size=4096)))["layer_height"] == "0.2"
    assert await read_metadata(chunks(b"; plain gcode\nG28\n")) == {}
    assert await read_metadata(chunks(b"GCDE")) == {}


async def test_prusalink_reports_bgcode_metadata_once_per_job():
    module = build(PrusaLinkModule, api_key="k")
    job = {
        "id": 7,
        "progress": 10,
        "file": {
            "display_name": "Gears_INDX.bgcode",
            "name": "GEARS_~1.BGC",
            "refs": {"download": "/usb/GEARS_~1.BGC"},
        },
    }
    routes = {
        ("GET", "/api/v1/status"): (200, {"printer": {"state": "PRINTING"}}),
        ("GET", "/api/v1/job"): (200, job),
    }
    module.request = FakeHttp(routes)
    downloads = []

    def stream(path, **_kwargs):
        downloads.append(path)
        return chunks(INDX, size=512)

    module.stream = stream
    first = await module.read_state()
    assert first["file_metadata"] is None
    await module.metadata_task
    second = PrinterMessage.validate_python(await module.read_state())
    assert second.file_metadata["filament_type"] == "PLA;PLA;PETG"
    await module.read_state()
    assert downloads == ["/usb/GEARS_~1.BGC"]

    # Plain G-code jobs and idle printers carry no metadata.
    job["file"] = {"display_name": "x.gcode", "refs": {"download": "/usb/X.GCO"}}
    assert (await module.read_state())["file_metadata"] is None
    routes[("GET", "/api/v1/job")] = (204, None)
    assert (await module.read_state())["file_metadata"] is None

    # Download failures are logged once per job, not retried every poll.
    async def broken(*_args, **_kwargs):
        raise OSError("reset")
        yield b""  # pragma: no cover

    module.stream = lambda path, **_kwargs: (downloads.append(path), broken())[1]
    routes[("GET", "/api/v1/job")] = (200, {**job, "id": 8, "file": INDX_FILE})
    assert (await module.read_state())["file_metadata"] is None
    await module.metadata_task
    assert (await module.read_state())["file_metadata"] is None
    assert downloads.count("/usb/OTHER~1.BGC") == 1


INDX_FILE = {"display_name": "Other.bgcode", "refs": {"download": "/usb/OTHER~1.BGC"}}


async def test_bgcode_send_is_limited_to_prusalink(tmp_path, db, db_engine):
    data = tmp_path / "download.data"
    data.write_bytes(BGCODE)
    transfers = SimpleNamespace(
        start_download=lambda url, **kwargs: (url, kwargs),
        wait=AsyncMock(return_value=data),
        remove=AsyncMock(),
    )
    request = {"url": "http://x/f", "sha256": "a" * 64, "filename": "g.bgcode"}
    octoprint = build(OctoPrintModule, api_key="k")
    octoprint.context = SimpleNamespace(
        logger=logging.getLogger("t"), transfers=transfers
    )
    with pytest.raises(ValueError, match="does not accept"):
        await octoprint.execute("octoprint.print_file", request)
    prusa = build(PrusaLinkModule, api_key="k")
    prusa.context = octoprint.context
    prusa.upload = AsyncMock(return_value={"filename": "g.bgcode", "started": True})
    result = await prusa.execute("prusalink.print_file", request)
    assert result["filename"] == "g.bgcode"
    prusa.upload.assert_awaited_once_with("g.bgcode", BGCODE, True)

    printer = Printer(name="K1C", provider="moonraker")
    item = PrintFile(filename="g.bgcode", size=1, sha256="a" * 64)
    db.add_all([printer, item])
    await db.commit()
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    with pytest.raises(DomainError, match="PrusaLink"):
        await print_files.send_file(
            sessions, printer.id, item.id, True, "http://x/", None
        )


async def test_reported_metadata_drives_per_tool_usage(db):
    printer = Printer(name="INDX", provider="prusalink", tool_count=3)
    printer.set_tool(2, spool_provider="spoolman", spool_id=8)
    db.add(printer)
    await db.commit()
    values = await read_metadata(chunks(INDX, size=1024))
    now = get_datetime_utc()

    def report(state, **extra):
        return PrinterState(
            printer_id=str(printer.id),
            printer_version=printer.version,
            observed_at=get_datetime_utc().isoformat(),
            state=state,
            filename="Gears_INDX.bgcode",
            **extra,
        )

    await record_state(db, report("printing", progress=0.1))
    await db.commit()
    # Metadata arriving within the throttle interval is still stored at once.
    await asyncio.sleep(0.01)
    await record_state(db, report("printing", progress=0.2, file_metadata=values))
    await db.commit()
    stored = (await db.exec(select(PrintJob))).one()
    assert stored.file_metadata["tool_count"] == 3
    assert stored.file_metadata["filament_used_mm"] == 400
    # A later report does not replace the first metadata.
    await asyncio.sleep(0.01)
    await record_state(
        db, report("completed", progress=1.0, file_metadata={"filament_type": "ASA"})
    )
    await db.commit()
    await db.refresh(stored)
    assert stored.state == "completed" and stored.file_metadata["tool_count"] == 3

    # A same-named uploaded file is ignored in favour of the printed file.
    other = PrintFile(
        filename="Gears_INDX.bgcode",
        size=1,
        sha256="",
        tools=[{"index": 1, "used_mm": 999}],
    )
    planned = usage.plan_usage(stored, printer, other)
    assert [(e.tool, e.used_mm, e.used_g, e.spool_id) for e in planned] == [
        (0, 100.0, 0.3, None),
        (2, 300.0, 0.9, 8),
    ]
    assert planned[1].material == "PETG"
    job_without = PrintJob(
        printer_id=uuid.uuid4(),
        filename="x",
        state="completed",
        started_at=now,
        last_observed_at=now,
    )
    assert [e.tool for e in usage.plan_usage(job_without, printer, other)] == [1]

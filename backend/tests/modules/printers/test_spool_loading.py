"""Loading a spool on a printer: status Active and FilaMan printer locations."""

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.modules.printers import settings as printer_settings
from app.modules.printers.inventory import filaman
from app.modules.printers.models import LocalSpool, Printer, PrinterLogEntry
from tests.modules.printers.inventory_data import FILAMAN_SPOOL

pytestmark = pytest.mark.anyio
PAGE = {"page": 1, "page_size": 200, "total": 1}
STATUSES = [
    {"id": 1, "key": "new", "label": "New"},
    {"id": 4, "key": "active", "label": "Active"},
]
DRY_BOX = {"id": 2, "name": "Dry box"}


def _printer_location(printer: Printer, name: str = "MK4") -> dict:
    return {"id": 9, "name": name, "identifier": filaman.printer_identifier(printer.id)}


@pytest.fixture
def filaman_on(fake_filaman, settings, monkeypatch):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    monkeypatch.setattr(filaman, "_status_cache", [])
    fake_filaman.routes.update(
        {
            ("GET", "/spools/statuses"): STATUSES,
            ("GET", "/spools/21"): {**FILAMAN_SPOOL, "status_id": 1},
            ("POST", "/spools/21/status"): {"id": 5},
            ("POST", "/spools/21/move"): {"id": 6},
            ("POST", "/locations"): {"id": 9},
        }
    )
    return fake_filaman


async def _assign(client, headers, printer, spool_id, tool=0):
    response = await client.put(
        f"/api/v1/printer-dashboard/{printer.id}/spool",
        headers=headers,
        json={"spool_id": spool_id, "tool": tool},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _notes(db, printer) -> list[str]:
    rows = await db.exec(
        select(PrinterLogEntry)
        .where(PrinterLogEntry.printer_id == printer.id)
        .order_by(PrinterLogEntry.created_at)
    )
    return [row.note for row in rows.all()]


async def test_filaman_spool_follows_the_printer(
    client, superuser_token_headers, db, filaman_on
):
    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    printer_id = printer.id

    await _assign(client, superuser_token_headers, printer, 21)
    writes = [(path, call["json"]) for _m, path, call in filaman_on.writes()]
    assert writes == [
        ("/spools/21/status", {"status": "active", "note": "Loaded on MK4"}),
        ("/locations", {"name": "MK4", "identifier": f"modular-app:{printer_id}"}),
        ("/spools/21/move", {"location_id": 9, "note": "Loaded on MK4"}),
    ]
    assert (await _notes(db, printer))[-1] == (
        "FilaMan #21 set to Active; FilaMan #21 moved to MK4"
    )

    # Removed: back to the location it came from.
    filaman_on.calls.clear()
    filaman_on.routes.update(
        {
            ("GET", "/locations"): {
                **PAGE,
                "items": [DRY_BOX, _printer_location(printer)],
            },
            ("GET", "/spools/21"): {**FILAMAN_SPOOL, "location_id": 9, "status_id": 4},
            ("GET", "/spools/21/events"): {
                **PAGE,
                "items": [
                    {"event_type": "consumption"},
                    {
                        "event_type": "move_location",
                        "from_location_id": 2,
                        "to_location_id": 9,
                    },
                ],
            },
        }
    )
    await _assign(client, superuser_token_headers, printer, None)
    writes = [(path, call["json"]) for _m, path, call in filaman_on.writes()]
    assert writes == [
        ("/spools/21/move", {"location_id": 2, "note": "Removed from MK4"}),
    ]
    assert (await _notes(db, printer))[-1] == "FilaMan #21 moved back to Dry box"

    # Loaded again while already there and Active: nothing to send.
    filaman_on.calls.clear()
    await _assign(client, superuser_token_headers, printer, 21)
    assert filaman_on.writes() == []


async def test_one_location_per_tool(client, superuser_token_headers, db, filaman_on):
    printer = Printer(name="INDX", provider="prusalink", tool_count=8)
    db.add(printer)
    await db.commit()
    await _assign(client, superuser_token_headers, printer, 21, tool=3)
    writes = [(path, call["json"]) for _m, path, call in filaman_on.writes()]
    assert writes[1:] == [
        (
            "/locations",
            {"name": "INDX T3", "identifier": f"modular-app:{printer.id}:T3"},
        ),
        ("/spools/21/move", {"location_id": 9, "note": "Loaded on INDX T3"}),
    ]

    # Moved T3 -> T0 meanwhile; removing it from T0 skips the tool-to-tool move.
    filaman_on.calls.clear()
    await db.refresh(printer)
    printer.set_tool(0, spool_provider="filaman", spool_id=21)
    printer.set_tool(3, spool_provider=None, spool_id=None)
    db.add(printer)
    await db.commit()
    tool0 = {"id": 10, "name": "INDX T0", "identifier": f"modular-app:{printer.id}"}
    tool3 = {"id": 9, "name": "INDX T3", "identifier": f"modular-app:{printer.id}:T3"}
    filaman_on.routes.update(
        {
            ("GET", "/locations"): {**PAGE, "items": [DRY_BOX, tool0, tool3]},
            ("GET", "/spools/21"): {**FILAMAN_SPOOL, "location_id": 10, "status_id": 4},
            ("GET", "/spools/21/events"): {
                **PAGE,
                "items": [
                    {
                        "event_type": "move_location",
                        "from_location_id": 9,
                        "to_location_id": 10,
                    },
                    {
                        "event_type": "move_location",
                        "from_location_id": 2,
                        "to_location_id": 9,
                    },
                ],
            },
        }
    )
    await _assign(client, superuser_token_headers, printer, None, tool=0)
    writes = [(path, call["json"]) for _m, path, call in filaman_on.writes()]
    assert writes == [
        ("/spools/21/move", {"location_id": 2, "note": "Removed from INDX T0"}),
    ]


async def test_driver_slots_and_failures_keep_the_assignment(
    client, superuser_token_headers, db, filaman_on
):
    printer = Printer(name="Core One", provider="prusalink")
    db.add(printer)
    await db.commit()
    # In a FilaMan printer driver's slot: the driver owns the location.
    filaman_on.routes[("GET", "/locations")] = {
        **PAGE,
        "items": [
            {"id": 2, "name": "AMS 1", "custom_fields": {"managed_by": "x_plugin"}},
            _printer_location(printer, "Old name"),
        ],
    }
    del filaman_on.routes[("POST", "/spools/21/status")]  # missing permission
    assigned = await _assign(client, superuser_token_headers, printer, 21)
    assert assigned["spool_id"] == 21
    assert [path for _m, path, _c in filaman_on.writes()] == ["/spools/21/status"]
    patch = [call for call in filaman_on.calls if call[0] == "PATCH"]
    assert patch == [("PATCH", "/locations/9", {"json": {"name": "Core One"}})]
    assert (await _notes(db, printer))[-1].startswith("Setting Active failed:")


async def test_settings_off(
    client, superuser_token_headers, db, filaman_on, monkeypatch
):
    config = await printer_settings.inventory_config()
    off = config.model_copy(
        update={"activate_loaded_spools": False, "filaman_printer_locations": False}
    )

    async def resolve(_session=None):
        return off

    monkeypatch.setattr(printer_settings, "inventory_config", resolve)
    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    await _assign(client, superuser_token_headers, printer, 21)
    assert filaman_on.writes() == []


async def test_local_spool_becomes_active(
    client, superuser_token_headers, db, settings
):
    del settings
    spool = LocalSpool(name="Galaxy Black", material="PLA", status="opened")
    printer = Printer(name="MK4", provider="prusalink")
    db.add_all([spool, printer])
    await db.commit()
    spool_id = spool.id
    await _assign(client, superuser_token_headers, printer, spool_id)
    assert (await _notes(db, printer))[
        -1
    ] == f"Local inventory #{spool_id} set to Active"
    await db.refresh(spool)
    assert spool.status == "active"

import logging
import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from agent import printers as agent_wire
from agent.modules.moonraker import MoonrakerModule
from app.core.datetime import get_datetime_utc
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentMessage
from app.modules.agents.service import accept_data
from app.modules.printers import wire
from app.modules.printers.dashboard.overview import PrinterOverview, apply_snapshot
from app.modules.printers.models import Printer

pytestmark = pytest.mark.anyio


def envelope():
    return {
        "printer_id": str(uuid.uuid4()),
        "printer_version": 1,
        "observed_at": (get_datetime_utc() - timedelta(seconds=1)).isoformat(),
    }


async def test_standalone_agent_and_api_contracts_match():
    assert agent_wire.PrinterMessage.json_schema() == wire.PrinterMessage.json_schema()
    payload = agent_wire.PrinterState(
        **envelope(),
        state="printing",
        progress=0.25,
        temperatures=[{"name": "bed", "current": 60.0}],
    ).model_dump(mode="json")
    assert wire.PrinterMessage.validate_python(payload).state == "printing"
    for changes in (
        {"schema_version": 2},
        {"schema_version": True},
        {"progress": 2.0},
        {"current_layer": -1},
        {"current_layer": True},
        {"total_layers": 0},
        {"current_object": ""},
        {"estimated_duration": -1.0},
        {"estimated_duration": float("nan")},
        {"active_tool": ""},
        {"active_tool": 1},
        {"filament_used_mm": -1.0},
        {"filament_used_mm": float("nan")},
        {"progress": float("nan")},
        {"observed_at": "2026-01-01T12:00:00"},
        {"unknown": "field"},
        {"state": "standby"},
    ):
        with pytest.raises(ValidationError):
            wire.PrinterMessage.validate_python({**payload, **changes})


async def test_moonraker_emits_standard_state_and_connection():
    identifiers = envelope()
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")),
        {
            "printer_id": identifiers["printer_id"],
            "printer_version": 1,
            "provider_parms": {"url": "http://printer", "api_key": "never-send"},
        },
    )
    emit = AsyncMock()
    await module.publish(
        emit,
        "event",
        "moonraker.status",
        {
            **identifiers,
            "eventtime": 123,
            "estimated_duration": 3600,
            "status": {
                "print_stats": {
                    "state": "complete",
                    "filename": "part.gcode",
                    "print_duration": 42,
                    "info": {"current_layer": 12, "total_layer": 100},
                    "filament_used": 1234.5,
                },
                "virtual_sdcard": {"progress": 1.5},
                "exclude_object": {"current_object": "part_1"},
                "toolhead": {"extruder": "extruder1"},
                "extruder": {"temperature": 201.5, "target": 210},
                "heater_bed": {"temperature": 60, "target": 60},
                "box": {"secret": "never-send"},
            },
        },
    )
    state = wire.PrinterMessage.validate_python(emit.call_args.args[2])
    assert state.state == "completed" and state.progress == 1
    assert [temperature.name for temperature in state.temperatures] == ["nozzle", "bed"]
    assert state.estimated_duration == 3600
    assert (state.current_layer, state.total_layers, state.current_object) == (
        12,
        100,
        "part_1",
    )
    assert state.print_duration == 42
    assert state.active_tool == "extruder1"
    assert state.filament_used_mm == 1234.5
    view = PrinterOverview(
        id=identifiers["printer_id"],
        name="Printer",
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    apply_snapshot(
        view,
        {"payload": state.model_dump(mode="json"), "topic": "moonraker.status"},
        True,
        get_datetime_utc(),
    )
    assert (view.current_layer, view.total_layers, view.current_object) == (
        12,
        100,
        "part_1",
    )
    assert view.estimated_duration == 3600
    assert view.active_tool == "extruder1"
    assert view.filament_used_mm == 1234.5
    from app.modules.printers.dashboard.overview import Dashboard, visible_dashboard

    visible_dashboard(Dashboard(data=[view], count=1), False)
    assert (
        view.current_layer is None
        and view.total_layers is None
        and view.current_object is None
    )
    assert view.estimated_duration is None
    assert view.active_tool is None and view.filament_used_mm is None
    for tool, used in (("extruder", 0), (None, -1), (42, float("nan"))):
        await module.publish(
            emit,
            "event",
            "moonraker.status",
            {
                **identifiers,
                "status": {
                    "toolhead": {"extruder": tool},
                    "print_stats": {"filament_used": used},
                },
            },
        )
        updated = wire.PrinterMessage.validate_python(emit.call_args.args[2])
        assert updated.active_tool == (tool if isinstance(tool, str) else None)
        assert updated.filament_used_mm == (0 if used == 0 else None)
    assert "never-send" not in str(emit.call_args)
    assert "print_stats" not in str(emit.call_args)
    await module.publish(
        emit,
        "event",
        "moonraker.connection",
        {**identifiers, "state": "klippy_shutdown"},
    )
    assert (
        wire.PrinterMessage.validate_python(emit.call_args.args[2]).connection
        == "offline"
    )


async def test_provider_independent_reports_validate_assignment_and_update_inventory(
    db,
):
    printer = Printer(name="Manual", provider="prusalink", model="Manual model")
    db.add(printer)
    await db.flush()
    instance = uuid.uuid4()
    agent = Agent(
        name="Future driver",
        applied_revision=1,
        configuration={
            "instances": [
                {
                    "id": str(instance),
                    "plugin": "prusalink",
                    "config": {"printer_id": str(printer.id)},
                }
            ]
        },
    )
    db.add(agent)
    await db.commit()
    headers = {**envelope(), "printer_id": str(printer.id)}
    store = AsyncMock()
    store.receive.return_value = True

    async def send(payload, topic="prusalink.status", device=instance):
        return await accept_data(
            db,
            agent,
            AgentMessage(
                version=1,
                id=uuid.uuid4(),
                type="event",
                topic=topic,
                device_id=device,
                payload=payload,
            ),
            store,
            uuid.uuid4(),
        )

    state = wire.PrinterState(**headers, state="printing", progress=0.5).model_dump(
        mode="json"
    )
    assert await send(state)
    assert not await send({**state, "printer_version": 2})
    assert not await send(state, device=uuid.uuid4())
    assert not await send(state, device=None)
    assert not await send({**state, "schema_version": 2})
    assert not await send(state, topic="prusalink.info")
    assert not await send(
        {**state, "observed_at": (get_datetime_utc() + timedelta(hours=1)).isoformat()}
    )
    identity = wire.PrinterIdentity(
        **headers, name="Detected", firmware_version="1.2"
    ).model_dump(mode="json", exclude_none=True)
    assert await send(identity, topic="prusalink.info")
    await db.commit()
    await db.refresh(printer)
    assert printer.detected_name == "Detected" and printer.detected_version == "1.2"
    assert (
        printer.name == "Manual"
        and printer.model == "Manual model"
        and printer.version == 1
    )
    # Repeated standard identity reports also exercise SQLite timezone handling.
    identity["observed_at"] = get_datetime_utc().isoformat()
    assert await send(identity, topic="prusalink.info")
    await db.commit()
    view = PrinterOverview(
        id=printer.id,
        name=printer.name,
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    apply_snapshot(
        view, {"topic": "prusalink.status", "payload": state}, True, get_datetime_utc()
    )
    assert (
        view.state == "printing"
        and view.progress == 0.5
        and view.connection == "online"
    )


async def test_nexus_material_slots_and_selection_are_separate_from_tool():
    identifiers = envelope()
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")),
        {
            "printer_id": identifiers["printer_id"],
            "printer_version": 1,
            "provider_variant": "creality_nexusp",
            "provider_parms": {"url": "http://printer"},
        },
    )
    box = {
        "state": "connect",
        "enable": 1,
        "filament": 1,
        "last_tnn": "T1A",
        "T1": {
            "state": "connect",
            "filament": "B",
            "material_id": ["100003", "100004", "-1"],
            "color_value": ["0010101", "0FFFFFF"],
            "uuid": ["source-spool-a", "source-spool-b"],
        },
        "T2": {"state": "disconnect"},
    }
    emit = AsyncMock()

    async def report():
        await module.publish(
            emit,
            "event",
            "moonraker.status",
            {
                **identifiers,
                "status": {"toolhead": {"extruder": "extruder"}, "box": box},
            },
        )
        return wire.PrinterMessage.validate_python(emit.call_args.args[2])

    state = await report()
    assert state.active_tool == "extruder"
    assert state.active_material_slot == "T1B" and state.last_material_slot == "T1A"
    assert [slot.id for slot in state.material_slots] == ["T1A", "T1B", "T1C", "T1D"]
    assert state.material_slots[1].source_spool_id == "source-spool-b"
    assert state.material_slots[2].source_material_id is None
    view = PrinterOverview(
        id=identifiers["printer_id"],
        name="Printer",
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    apply_snapshot(
        view,
        {"topic": "moonraker.status", "payload": state.model_dump(mode="json")},
        True,
        get_datetime_utc(),
    )
    assert view.active_material_slot == "T1B" and len(view.material_slots) == 4
    from app.modules.printers.dashboard.overview import Dashboard, visible_dashboard

    visible_dashboard(Dashboard(data=[view], count=1), False)
    assert (
        view.active_material_slot is None
        and view.last_material_slot is None
        and not view.material_slots
    )
    box["enable"] = 0
    assert (await report()).active_material_slot is None
    box["enable"] = 1
    box["T1"]["filament"] = "None"
    assert (await report()).active_material_slot is None
    box["last_tnn"] = "invalid"
    assert (await report()).last_material_slot is None
    module.config.provider_variant = "default"
    assert not (await report()).material_slots


async def test_cfs_remaining_environment_and_material_names():
    from app.modules.printers.dashboard.overview import Dashboard, visible_dashboard
    from app.modules.printers.materials.colors import color_hex, material_name

    identifiers = envelope()
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")),
        {
            "printer_id": identifiers["printer_id"],
            "printer_version": 1,
            "provider_variant": "creality",
            "provider_parms": {"url": "http://printer"},
        },
    )
    # K2 CFS style: no unit "state", material_type instead of material_id.
    box = {
        "T1": {
            "temperature": 27.5,
            "dry_and_humidity": 31,
            "material_type": ["100003", "999999", "-1", "-1"],
            "color_value": ["0F7B30F", "0FFFFFF", "-1", "-1"],
            "remain_len": [80, 12.5, -1, 140],
        },
        "T2": {"dry_and_humidity": 20},
    }
    emit = AsyncMock()
    await module.publish(
        emit,
        "event",
        "moonraker.status",
        {**identifiers, "status": {"box": box}},
    )
    state = wire.PrinterMessage.validate_python(emit.call_args.args[2])
    assert [unit.id for unit in state.material_units] == ["T1"]
    assert state.material_units[0].humidity == 31
    assert state.material_units[0].temperature == 27.5
    assert [slot.remaining_percent for slot in state.material_slots] == [
        80,
        12.5,
        None,
        None,
    ]
    assert state.material_slots[0].source_material_id == "100003"

    view = PrinterOverview(
        id=identifiers["printer_id"],
        name="Printer",
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    apply_snapshot(
        view,
        {"topic": "moonraker.status", "payload": state.model_dump(mode="json")},
        True,
        get_datetime_utc(),
    )
    assert view.material_slots[0].material_name == "PETG"
    assert view.material_slots[0].color_hex == "#F7B30F"
    assert view.material_slots[1].material_name is None  # unknown code stays raw
    assert view.material_units[0].humidity == 31
    visible_dashboard(Dashboard(data=[view], count=1), False)
    assert not view.material_units and not view.material_slots

    assert material_name(" 104001 ") == "Hyper PLA" and material_name(None) is None
    assert color_hex("#ff0000") == "#FF0000" and color_hex("FF0000FF") == "#FF0000"
    assert color_hex("-1") is None and color_hex("xyz") is None


async def test_dynamic_temperatures_and_error_message():
    identifiers = envelope()
    module = MoonrakerModule(
        SimpleNamespace(logger=logging.getLogger("test")),
        {
            "printer_id": identifiers["printer_id"],
            "printer_version": 1,
            "provider_parms": {"url": "http://printer", "api_key": "private-key"},
        },
    )
    emit = AsyncMock()
    status = {
        "print_stats": {"state": "error", "message": "Print failed"},
        "webhooks": {"state": "shutdown", "state_message": "Heater failed private-key"},
        "toolhead": {"extruder": "extruder1"},
        "extruder": {"temperature": 200, "target": 210},
        "extruder1": {"temperature": 220, "target": 230},
        "temperature_sensor mcu": {"temperature": 45},
        "heater_generic chamber": {"temperature": 40, "target": 50},
        "temperature_fan host": {"temperature": 35, "target": 40},
    }
    await module.publish(
        emit, "event", "moonraker.status", {**identifiers, "status": status}
    )
    state = wire.PrinterMessage.validate_python(emit.call_args.args[2])
    assert state.state == "error"
    assert state.message == "Heater failed [redacted]"
    assert state.active_tool == "extruder1"
    assert len(state.temperatures) == 5
    assert (
        next(t for t in state.temperatures if t.name == "temperature_sensor mcu").target
        is None
    )
    view = PrinterOverview(
        id=identifiers["printer_id"],
        name="Printer",
        group=None,
        model=None,
        detected_model=None,
        detected_name=None,
        detected_version=None,
    )
    apply_snapshot(
        view, {"payload": state.model_dump(mode="json")}, True, get_datetime_utc()
    )
    assert view.message == state.message
    assert len(view.temperatures) == 5
    status["webhooks"] = {"state": "ready"}
    await module.publish(
        emit, "event", "moonraker.status", {**identifiers, "status": status}
    )
    assert emit.call_args.args[2]["message"] == "Print failed"
    status["print_stats"] = {"state": "printing", "message": ""}
    await module.publish(
        emit, "event", "moonraker.status", {**identifiers, "status": status}
    )
    assert emit.call_args.args[2]["message"] is None

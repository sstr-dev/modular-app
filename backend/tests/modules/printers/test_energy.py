from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.homeassistant import api as home_assistant
from app.integrations.homeassistant.config import get_settings
from app.modules.printers.inventory import usage
from app.modules.printers.models import (
    Printer,
    PrinterCostSettings,
    PrinterLogEntry,
    PrintJob,
)
from app.modules.printers.power import energy, smart_plug
from app.modules.printers.power import live as plug_live

pytestmark = pytest.mark.anyio
START = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
END = START + timedelta(hours=2)
ENERGY = "sensor.k1c_plug_energy"
POWER = "sensor.k1c_plug_power"
SWITCH = "switch.k1c_plug"


def at(minutes: float) -> str:
    return (START + timedelta(minutes=minutes)).isoformat()


HISTORY = {
    # kWh meter that resets during the print (e.g. plug restarted).
    ENERGY: [
        {
            "entity_id": ENERGY,
            "state": "12.10",
            "last_changed": (START - timedelta(hours=1)).isoformat(),
            "attributes": {"unit_of_measurement": "kWh", "device_class": "energy"},
        },
        {"state": "12.20", "last_changed": at(30)},
        {"state": "unavailable", "last_changed": at(40)},
        {"state": "0.05", "last_changed": at(60)},
        {"state": "0.15", "last_changed": at(120)},
    ],
    # 100 W for the first hour, 300 W for the second.
    POWER: [
        {
            "entity_id": POWER,
            "state": "100",
            "last_changed": (START - timedelta(minutes=5)).isoformat(),
            "attributes": {"unit_of_measurement": "W", "device_class": "power"},
        },
        {"state": "300", "last_changed": at(60)},
    ],
}
STATES = [
    {
        "entity_id": ENERGY,
        "state": "0.15",
        "attributes": {
            "unit_of_measurement": "kWh",
            "device_class": "energy",
            "friendly_name": "K1C plug energy",
        },
    },
    {
        "entity_id": POWER,
        "state": "250",
        "attributes": {"unit_of_measurement": "W", "friendly_name": "K1C plug power"},
    },
    {"entity_id": "light.kitchen", "state": "on", "attributes": {}},
    {"entity_id": SWITCH, "state": "on", "attributes": {"friendly_name": "K1C plug"}},
]


@pytest.fixture
def ha(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "HOMEASSISTANT_URL", "http://ha:8123")
    monkeypatch.setattr(settings, "HOMEASSISTANT_TOKEN", SecretStr("token"))
    calls = []

    async def request_json(
        _label, method, url, *, timeout, headers, params=None, json=None
    ):
        assert headers == {"Authorization": "Bearer token"} and timeout > 0
        path = url.removeprefix("http://ha:8123")
        calls.append((path, json if method == "POST" else params))
        if method == "POST" and path.startswith("/api/services/"):
            return []
        if path == "/api/config":
            return {"version": "2026.11.1"}
        if path == "/api/states":
            return STATES
        if path.startswith("/api/states/"):
            entity = path.rsplit("/", 1)[1]
            match = [item for item in STATES if item["entity_id"] == entity]
            if not match:
                raise DomainError(status_code=404, detail="Not found in HA")
            return match[0]
        if path.startswith("/api/history/period/"):
            return [HISTORY.get(params["filter_entity_id"], [])]
        raise AssertionError(path)

    monkeypatch.setattr(home_assistant, "request_json", request_json)
    # Module-level caches of the live endpoint.
    monkeypatch.setattr(plug_live, "_live", None)
    monkeypatch.setattr(plug_live, "_job_start", {})
    return calls


def live(monkeypatch, *views):
    """Live dashboard views: (printer_id, connection, state)."""
    from types import SimpleNamespace

    async def fake(_session, printer_id=None):
        return [
            SimpleNamespace(id=item, connection=connection, state=state)
            for item, connection, state in views
            if printer_id is None or item == printer_id
        ]

    monkeypatch.setattr(plug_live, "_live_views", fake)


def test_meter_delta_power_integral_and_validation():
    readings = energy.samples(HISTORY[ENERGY], START)
    assert readings[0] == (START, 12.10)
    # 0.10 before the reset, 0.05 after it, then 0.10.
    assert energy.meter_delta(readings) == pytest.approx(0.25)
    assert energy.meter_delta(readings[:1]) is None
    power = energy.samples(HISTORY[POWER], START)
    assert energy.power_integral(power, END) == pytest.approx(400)
    with pytest.raises(ValidationError):
        smart_plug.EnergyMeter()
    with pytest.raises(ValidationError):
        smart_plug.EnergyMeter(energy_entity="not an entity")


async def test_measure_prefers_energy_and_falls_back_to_power(ha):
    client = await home_assistant.client()
    meter = smart_plug.EnergyMeter(energy_entity=ENERGY, power_entity=POWER)
    result = await energy.measure(client, meter, START, END)
    assert (result.kwh, result.method) == (pytest.approx(0.25), "energy")
    path, params = ha[0]
    assert path == "/api/history/period/2026-11-14T08%3A00%3A00%2B00%3A00"
    assert params["filter_entity_id"] == ENERGY
    power_only = smart_plug.EnergyMeter(power_entity=POWER)
    result = await energy.measure(client, power_only, START, END)
    assert (result.kwh, result.method) == (pytest.approx(0.4), "power")
    assert await energy.measure(client, meter, END, START) is None


@pytest.mark.usefixtures("ha")
async def test_closed_print_uses_measured_energy(db, db_engine):
    db.add(
        PrinterCostSettings(energy_price_per_kwh=0.5, hourly_rate=0, power_watts=1000)
    )
    printer = Printer(
        name="K1C",
        provider="moonraker",
        energy_meter={"source": "homeassistant", "energy_entity": ENERGY},
    )
    missing = Printer(
        name="Ender",
        provider="moonraker",
        energy_meter={"energy_entity": "sensor.gone"},
    )
    db.add_all([printer, missing])
    await db.commit()
    printer_id, missing_id = printer.id, missing.id
    jobs = [
        PrintJob(
            printer_id=item,
            filename="part.gcode",
            state="completed",
            started_at=START,
            finished_at=END,
            last_observed_at=END,
            print_duration=7200,
        )
        for item in (printer_id, missing_id)
    ]
    db.add_all(jobs)
    await db.commit()
    job_ids = [job.id for job in jobs]
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    for job_id in job_ids:
        async with sessions() as session:
            await usage.record_usage(session, job_id)
    db.expire_all()
    measured = await db.get(PrintJob, job_ids[0])
    assert measured.energy_kwh == pytest.approx(0.25)
    assert measured.cost["energy_source"] == "measured"
    assert measured.cost["energy"] == pytest.approx(0.125)
    # No history for the second meter: estimate from the default power.
    estimated = await db.get(PrintJob, job_ids[1])
    assert estimated.energy_kwh is None
    assert estimated.cost["energy_source"] == "estimated"
    assert estimated.cost["energy_kwh"] == 2.0


@pytest.mark.usefixtures("ha")
async def test_energy_api(client, superuser_token_headers, db):
    headers = superuser_token_headers
    status = await client.get("/api/v1/printer-energy/status", headers=headers)
    assert status.json() == {
        "enabled": True,
        "reachable": True,
        "version": "2026.11.1",
        "error": None,
    }
    sensors = (
        await client.get("/api/v1/printer-energy/sensors", headers=headers)
    ).json()
    assert [(item["entity_id"], item["kind"]) for item in sensors] == [
        (ENERGY, "energy"),
        (POWER, "power"),
        (SWITCH, "switch"),
    ]

    printer = Printer(name="K1C", provider="moonraker")
    db.add(printer)
    await db.commit()
    printer_id = printer.id
    reading_url = f"/api/v1/printer-energy/printers/{printer_id}/reading"
    assert (await client.get(reading_url, headers=headers)).status_code == 409
    saved = await client.put(
        f"/api/v1/printer-costs/printers/{printer_id}",
        headers=headers,
        json={
            "power_watts": None,
            "hourly_rate": None,
            "energy_meter": {"energy_entity": ENERGY, "power_entity": POWER},
        },
    )
    assert saved.status_code == 200
    assert saved.json()["energy_meter"]["energy_entity"] == ENERGY
    reading = (await client.get(reading_url, headers=headers)).json()
    assert (reading["energy_kwh"], reading["power_w"]) == (0.15, 250)

    # Recalculation measures prints without measured energy.
    job = PrintJob(
        printer_id=printer_id,
        filename="old.gcode",
        state="completed",
        started_at=START,
        finished_at=END,
        last_observed_at=END,
    )
    db.add(job)
    await db.commit()
    result = await client.post("/api/v1/printer-costs/recalculate", headers=headers)
    assert result.json() == {"updated": 1, "measured": 1}

    # Unknown entity: logged, the print keeps the estimate.
    await client.put(
        f"/api/v1/printer-costs/printers/{printer_id}",
        headers=headers,
        json={"energy_meter": {"energy_entity": "sensor.unknown"}},
    )
    assert (await client.get(reading_url, headers=headers)).status_code == 404


async def test_disabled_without_configuration(
    client, superuser_token_headers, db, monkeypatch
):
    monkeypatch.setattr(get_settings(), "HOMEASSISTANT_URL", None)
    headers = superuser_token_headers
    status = await client.get("/api/v1/printer-energy/status", headers=headers)
    assert status.json()["enabled"] is False
    assert (
        await client.get("/api/v1/printer-energy/sensors", headers=headers)
    ).status_code == 409
    assert (await db.exec(select(PrinterLogEntry))).all() == []


async def test_live_energy_of_running_print(
    ha, client, normal_user_token_headers, db, monkeypatch
):
    from tests.modules.printers.test_inventory import grant

    await grant(db, "printers:read")
    monkeypatch.setitem(STATES[0], "state", "12.60")
    db.add(PrinterCostSettings(currency="CHF", energy_price_per_kwh=0.3))
    printer = Printer(
        name="K1C",
        provider="moonraker",
        energy_meter={"energy_entity": ENERGY, "power_entity": POWER},
    )
    plain = Printer(name="Ender", provider="moonraker")
    db.add_all([printer, plain])
    await db.commit()
    printer_id = printer.id
    db.add(
        PrintJob(
            printer_id=printer_id,
            filename="part.gcode",
            state="printing",
            started_at=START,
            last_observed_at=START,
        )
    )
    await db.commit()
    live(monkeypatch, (printer_id, "online", "printing"))
    url = "/api/v1/printer-dashboard/energy"
    data = (await client.get(url, headers=normal_user_token_headers)).json()
    assert len(data) == 1
    item = data[0]
    assert item["printer_id"] == str(printer_id)
    assert (item["power_w"], item["meter_kwh"]) == (250, 12.6)
    # Meter at the print's start was 12.10 kWh.
    assert item["job_energy_kwh"] == pytest.approx(0.5)
    assert (item["job_energy_cost"], item["currency"]) == (pytest.approx(0.15), "CHF")
    history_calls = sum("/history/" in path for path, _ in ha)
    # Cached: a second dashboard does not query Home Assistant again.
    await client.get(url, headers=normal_user_token_headers)
    assert sum("/history/" in path for path, _ in ha) == history_calls


async def test_switch_power_and_offline_printers(
    ha, client, normal_user_token_headers, db, monkeypatch
):
    from tests.modules.printers.test_inventory import grant

    headers = normal_user_token_headers
    await grant(db, "printers:read")
    printer = Printer(
        name="K1C",
        provider="moonraker",
        energy_meter={"power_entity": POWER, "switch_entity": SWITCH},
    )
    offline = Printer(
        name="Ender", provider="moonraker", energy_meter={"switch_entity": SWITCH}
    )
    plain = Printer(name="Mini", provider="prusalink")
    db.add_all([printer, offline, plain])
    await db.commit()
    printer_id, offline_id, plain_id = printer.id, offline.id, plain.id
    live(monkeypatch, (printer_id, "online", "idle"), (offline_id, "offline", "idle"))

    data = {
        item["printer_id"]: item
        for item in (
            await client.get("/api/v1/printer-dashboard/energy", headers=headers)
        ).json()
    }
    online_item, offline_item = data[str(printer_id)], data[str(offline_id)]
    assert (online_item["switch_state"], online_item["power_w"]) == ("on", 250)
    assert online_item["switchable"] and online_item["printer_online"]
    # Offline printers: only the switch is read (powered off or not), no power.
    assert offline_item["printer_online"] is False
    assert offline_item["switchable"] and offline_item["switch_state"] == "on"
    assert offline_item["power_w"] is None
    assert len(ha) == 3

    url = f"/api/v1/printer-dashboard/{printer_id}/power/off"
    assert (await client.post(url, headers=headers)).status_code == 403
    await grant(db, "printers:operate")
    job = PrintJob(
        printer_id=printer_id,
        filename="part.gcode",
        state="printing",
        started_at=START,
        last_observed_at=START,
    )
    db.add(job)
    await db.commit()
    blocked = await client.post(url, headers=headers)
    assert blocked.status_code == 409 and "printing" in blocked.json()["detail"]
    job.finished_at = END
    job.state = "completed"
    db.add(job)
    await db.commit()
    # Live state alone also blocks (print not recorded yet).
    live(monkeypatch, (printer_id, "online", "paused"))
    assert (await client.post(url, headers=headers)).status_code == 409
    live(monkeypatch, (printer_id, "online", "idle"))
    switched = await client.post(url, headers=headers)
    assert switched.status_code == 200
    assert ha[-1] == ("/api/services/switch/turn_off", {"entity_id": SWITCH})
    on = await client.post(
        f"/api/v1/printer-dashboard/{offline_id}/power/on", headers=headers
    )
    assert on.status_code == 200
    assert ha[-1] == ("/api/services/switch/turn_on", {"entity_id": SWITCH})
    notes = [
        (entry.kind, entry.note) for entry in (await db.exec(select(PrinterLogEntry)))
    ]
    assert ("command", f"Power off ({SWITCH})") in notes
    missing = await client.post(
        f"/api/v1/printer-dashboard/{plain_id}/power/on", headers=headers
    )
    assert missing.status_code == 409


def test_switch_entity_validation():
    assert smart_plug.EnergyMeter(switch_entity="switch.plug").switch_entity
    assert smart_plug.EnergyMeter(switch_entity="input_boolean.plug").switch_entity
    with pytest.raises(ValidationError):
        smart_plug.EnergyMeter(switch_entity="sensor.plug")

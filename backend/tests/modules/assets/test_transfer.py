import io
import json

import pytest
from openpyxl import Workbook, load_workbook

from tests.modules.assets.test_assets import ALL, BASE, create, grant
from tests.modules.assets.test_attachments import JPEG, PNG, blob, path, upload_image

pytestmark = pytest.mark.anyio

FIELDS = [
    {"key": "ieee", "label": "IEEE address"},
    {"key": "protocol", "label": "Protocol", "type": "select",
     "options": ["Zigbee", "Matter"], "required": True},
    {"key": "battery", "label": "Battery", "type": "bool"},
    {"key": "watts", "label": "Watts", "type": "number"},
]  # fmt: skip


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


def workbook(rows):
    book = Workbook()
    sheet = book.active
    sheet.title = "Devices"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


IOT = workbook(
    [
        ["Device", "IEEE", "Protocol", "Room", "Battery", "Watts", "Bought"],
        ["Door sensor", "00:11", "zigbee", "House / Hall", "ja", "", "01.02.2026"],
        ["Plug", "00:22", "Matter", "House / Office", "no", "1,5", "2026-03-04"],
        ["Broken", "00:33", "Thread", "House", "", "", ""],
        ["", "", "", "", "", "", ""],
    ]
)
MAPPING = {
    "Device": "name",
    "IEEE": "extra.ieee",
    "Protocol": "extra.protocol",
    "Room": "location",
    "Battery": "extra.battery",
    "Watts": "extra.watts",
    "Bought": "purchase_date",
}


async def run(client, headers, content, settings, filename="devices.xlsx"):
    response = await client.post(
        f"{BASE}/imports/run",
        headers=headers,
        files={"file": (filename, content)},
        data={"settings": json.dumps(settings)},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_import_iot_list(client, headers):
    kind = await create(
        client, headers, "/types",
        {"key": "iot", "name": "IoT", "field_definitions": FIELDS},
    )  # fmt: skip
    inspection = await client.post(
        f"{BASE}/imports/inspect",
        headers=headers,
        files={"file": ("devices.xlsx", IOT)},
        data={"type_id": kind["id"]},
    )
    assert inspection.status_code == 200, inspection.text
    found = inspection.json()
    assert (found["sheets"], found["row_count"]) == (["Devices"], 3)
    assert found["suggested"] == {
        "IEEE": "extra.ieee",
        "Protocol": "extra.protocol",
        "Battery": "extra.battery",
        "Watts": "extra.watts",
    }

    settings = {
        "type_id": kind["id"],
        "mapping": MAPPING,
        "match_on": ["extra.ieee"],
    }
    dry = await run(client, headers, IOT, settings)
    assert (dry["created_count"], dry["error_count"], dry["dry_run"]) == (2, 1, True)
    assert dry["errors"] == [
        {"row": 4, "message": "Protocol: 'Thread' is not one of the options"}
    ]
    assert (await client.get(BASE, headers=headers)).json()["count"] == 0

    real = await run(client, headers, IOT, {**settings, "dry_run": False})
    assert (real["created_count"], real["error_count"]) == (2, 1)
    assets = (await client.get(BASE, headers=headers, params={"sort": "name"})).json()
    door, plug = assets["data"]
    assert door["extra_fields"] == {
        "ieee": "00:11",
        "protocol": "Zigbee",
        "battery": True,
    }
    assert plug["extra_fields"]["watts"] == 1.5
    assert (door["location_name"], door["purchase_date"]) == ("Hall", "2026-02-01")
    locations = (await client.get(f"{BASE}/locations", headers=headers)).json()
    assert sorted(item["name"] for item in locations["data"]) == [
        "Hall", "House", "Office",
    ]  # fmt: skip

    # Same file again: matched by IEEE, updated instead of duplicated
    changed = workbook(
        [["Device", "IEEE", "Protocol"], ["Door sensor v2", "00:11", "Matter"]]
    )
    again = await run(
        client, headers, changed,
        {**settings, "mapping": {"Device": "name", "IEEE": "extra.ieee",
                                 "Protocol": "extra.protocol"}, "dry_run": False},
    )  # fmt: skip
    assert (again["created_count"], again["updated_count"]) == (0, 1)
    door = (await client.get(f"{BASE}/{door['id']}", headers=headers)).json()
    assert door["name"] == "Door sensor v2"
    assert door["extra_fields"]["protocol"] == "Matter"
    assert door["extra_fields"]["battery"] is True  # kept
    skipped = await run(
        client, headers, changed,
        {**settings, "mapping": {"Device": "name", "IEEE": "extra.ieee",
                                 "Protocol": "extra.protocol"},
         "on_duplicate": "skip", "dry_run": False},
    )  # fmt: skip
    assert skipped["skipped_count"] == 1

    # Unknown references without create_missing
    csv = b"Name;Location\nLamp;Nowhere\n"
    strict = await run(
        client, headers, csv,
        {"type_id": kind["id"], "mapping": {"Name": "name", "Location": "location"},
         "create_missing": False},
        filename="lamps.csv",
    )  # fmt: skip
    assert strict["errors"][0]["message"] == "Location 'Nowhere' does not exist"

    runs = (await client.get(f"{BASE}/imports/runs", headers=headers)).json()
    assert len(runs["data"]) == 5


async def test_import_rejects_bad_settings(client, headers):
    kind = await create(client, headers, "/types", {"key": "pc", "name": "PC"})
    for settings, message in (
        ({"type_id": kind["id"], "mapping": {"Device": "colour"}}, "Unknown target"),
        ({"type_id": kind["id"], "mapping": {"Device": "hostname"}}, "Map a column"),
        ({"type_id": kind["id"], "mapping": {"Nope": "name"}}, "Columns not in"),
    ):
        response = await client.post(
            f"{BASE}/imports/run",
            headers=headers,
            files={"file": ("devices.xlsx", IOT)},
            data={"settings": json.dumps(settings)},
        )
        assert response.status_code == 422
        assert message in response.json()["detail"]
    response = await client.post(
        f"{BASE}/imports/inspect",
        headers=headers,
        files={"file": ("macro.xlsm", IOT)},
    )
    assert response.status_code == 422


async def test_export_round_trip(client, headers):
    kind = await create(
        client, headers, "/types",
        {"key": "iot", "name": "IoT", "field_definitions": FIELDS},
    )  # fmt: skip
    await create(
        client, headers, "",
        {"name": "=cmd", "type_id": kind["id"], "asset_tag": "A-1",
         "extra_fields": {"protocol": "Zigbee", "battery": True}},
    )  # fmt: skip
    response = await client.get(
        f"{BASE}/export",
        headers=headers,
        params={"format": "xlsx", "type_id": kind["id"]},
    )
    assert response.status_code == 200
    assert "assets-" in response.headers["content-disposition"]
    rows = list(load_workbook(io.BytesIO(response.content)).active.values)
    header = list(rows[0])
    assert header[:4] == ["Type", "Name", "Status", "Asset tag"]
    assert header[-4:] == ["IEEE address", "Protocol", "Battery", "Watts"]
    assert rows[1][1] == "'=cmd"  # formula protection
    assert rows[1][header.index("Battery")] == "yes"

    csv = await client.get(f"{BASE}/export", headers=headers, params={"format": "csv"})
    assert csv.text.startswith("﻿Type,Name,Status")

    # The export's headers are suggested back as mapping
    inspection = await client.post(
        f"{BASE}/imports/inspect",
        headers=headers,
        files={"file": ("export.xlsx", response.content)},
        data={"type_id": kind["id"]},
    )
    suggested = inspection.json()["suggested"]
    assert suggested["Name"] == "name"
    assert suggested["Asset tag"] == "asset_tag"
    assert suggested["Protocol"] == "extra.protocol"

    for entity in ("locations", "companies", "people"):
        response = await client.get(
            f"{BASE}/export/{entity}", headers=headers, params={"format": "csv"}
        )
        assert response.status_code == 200, entity


async def test_import_profiles(client, headers):
    body = {"name": "IoT list", "mapping": MAPPING, "options": {"sheet": "Devices"}}
    profile = await create(client, headers, "/imports/profiles", body)
    await create(client, headers, "/imports/profiles", body, 409)
    response = await client.put(
        f"{BASE}/imports/profiles/{profile['id']}",
        headers=headers,
        json={**body, "name": "IoT"},
    )
    assert response.json()["name"] == "IoT"
    listing = (await client.get(f"{BASE}/imports/profiles", headers=headers)).json()
    assert [item["name"] for item in listing["data"]] == ["IoT"]
    response = await client.delete(
        f"{BASE}/imports/profiles/{profile['id']}", headers=headers
    )
    assert response.status_code == 200


async def test_logo_tree_and_thumbnails(client, headers, blob_storage):
    company = await create(client, headers, "/companies", {"name": "Acme"})
    logo = f"{BASE}/companies/{company['id']}/logo"
    response = await client.put(logo, headers=headers, files={"file": ("l.png", PNG)})
    assert response.json()["has_logo"] is True
    assert (await client.get(logo, headers=headers)).content == PNG
    response = await client.put(logo, headers=headers, files={"file": ("l.jpg", JPEG)})
    assert not blob(blob_storage, "asset-images", PNG).exists()  # replaced
    response = await client.put(logo, headers=headers, files={"file": ("x.txt", b"x")})
    assert response.status_code == 422
    assert (await client.delete(logo, headers=headers)).json()["has_logo"] is False
    assert not blob(blob_storage, "asset-images", JPEG).exists()

    kind = await create(client, headers, "/types", {"key": "pc", "name": "PC"})
    model = await create(
        client, headers, "/models", {"name": "M", "type_id": kind["id"]}
    )
    rack = await create(client, headers, "", {"name": "Rack", "type_id": kind["id"]})
    server = await create(
        client, headers, "",
        {"name": "Server", "type_id": kind["id"], "model_id": model["id"],
         "parent_id": rack["id"]},
    )  # fmt: skip
    model_image = await upload_image(
        client, headers, path("model", model["id"], "images"), PNG
    )
    listing = (await client.get(BASE, headers=headers, params={"sort": "name"})).json()
    assert [item["image_id"] for item in listing["data"]] == [None, model_image["id"]]
    own = await upload_image(
        client, headers, path("asset", server["id"], "images"), JPEG
    )
    detail = (await client.get(f"{BASE}/{server['id']}", headers=headers)).json()
    assert detail["image_id"] == own["id"]

    tree = (await client.get(f"{BASE}/tree", headers=headers)).json()
    assert tree["truncated"] is False
    nodes = {node["name"]: node for node in tree["data"]}
    assert nodes["Server"]["parent_id"] == rack["id"]
    assert nodes["Rack"]["type_name"] == "PC"


async def test_import_yaml_and_json(client, headers):
    kind = await create(
        client, headers, "/types",
        {"key": "iot", "name": "IoT", "field_definitions": FIELDS},
    )  # fmt: skip
    document = b"""
assets:
  - Name: Door sensor
    IEEE: "00:11"
    Protocol: zigbee
    Battery: true
    tags: [hall, door]
  - {Name: Plug, IEEE: "00:22", Protocol: Matter, Watts: 1.5}
"""
    inspection = await client.post(
        f"{BASE}/imports/inspect",
        headers=headers,
        files={"file": ("pasted.yaml", document)},
        data={"type_id": kind["id"]},
    )
    assert inspection.status_code == 200, inspection.text
    found = inspection.json()
    assert found["columns"] == ["Name", "IEEE", "Protocol", "Battery", "tags", "Watts"]
    assert found["sample"][0] == [
        "Door sensor",
        "00:11",
        "zigbee",
        "yes",
        "hall, door",
        "",
    ]
    settings = {
        "type_id": kind["id"],
        "mapping": {**found["suggested"], "Name": "name"},
        "dry_run": False,
    }
    result = await run(client, headers, document, settings, filename="pasted.yaml")
    assert (result["created_count"], result["error_count"]) == (2, 0)
    plug = next(
        item
        for item in (await client.get(BASE, headers=headers)).json()["data"]
        if item["name"] == "Plug"
    )
    assert plug["extra_fields"]["watts"] == 1.5

    as_json = b'[{"Name": "Lamp", "Protocol": "Thread"}]'
    response = await client.post(
        f"{BASE}/imports/inspect",
        headers=headers,
        files={"file": ("pasted.json", as_json)},
        data={"type_id": kind["id"]},
    )
    assert response.json()["columns"] == ["Name", "Protocol"]
    for bad, detail in ((b"- [1, 2]", "list of entries"), (b"a: [", "Invalid YAML")):
        response = await client.post(
            f"{BASE}/imports/inspect",
            headers=headers,
            files={"file": ("pasted.yaml", bad)},
            data={"type_id": kind["id"]},
        )
        assert response.status_code == 422
        assert detail in response.json()["detail"]

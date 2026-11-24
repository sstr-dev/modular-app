import pytest
import yaml

from tests.modules.assets.test_assets import ALL, BASE, create, grant

pytestmark = pytest.mark.anyio

TYPES = """
types:
  - key: printer_3d
    name: 3D printer
    category: peripheral
    fields:
      - {key: nozzle_mm, label: Nozzle, type: number, unit: mm, default: 0.4}
      - {key: kinematics, label: Kinematics, type: select,
         options: [CoreXY, Bedslinger, Delta]}
    models:
      - {name: K1C, manufacturer: Creality, defaults: {kinematics: CoreXY}}
  - key: broken
    name: Broken
    fields:
      - {key: pick, label: Pick, type: select}
"""


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


async def post(client, headers, path, status=200, files=None, **data):
    data = {key: str(value).lower() if isinstance(value, bool) else value
            for key, value in data.items()}  # fmt: skip
    response = await client.post(
        f"{BASE}{path}", headers=headers, data=data, files=files
    )
    assert response.status_code == status, response.text
    return response.json()


async def test_definitions(client, headers):
    dry = await post(client, headers, "/definitions/import", text=TYPES)
    assert dry["dry_run"] is True
    assert (dry["created"], dry["error_count"]) == (3, 1)  # type, company, model
    assert dry["errors"][0]["item"] == "broken"
    assert "needs options" in dry["errors"][0]["message"]
    types = (await client.get(f"{BASE}/types", headers=headers)).json()
    assert types["count"] == 0  # dry run wrote nothing

    done = await post(client, headers, "/definitions/import", text=TYPES, dry_run=False)
    assert [(i["kind"], i["action"]) for i in done["items"]] == [
        ("type", "created"), ("company", "created"), ("model", "created"),
    ]  # fmt: skip
    again = await post(
        client, headers, "/definitions/import", text=TYPES, dry_run=False
    )
    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 2)

    # A new field is added, existing ones stay
    extra = """
- key: printer_3d
  name: 3D printer
  category: peripheral
  fields: [{key: enclosed, label: Enclosed, type: bool}]
"""
    result = await post(
        client, headers, "/definitions/import", text=extra, dry_run=False
    )
    assert result["updated"] == 1
    kind = (await client.get(f"{BASE}/types", headers=headers)).json()["data"][0]
    assert [f["key"] for f in kind["field_definitions"]] == [
        "nozzle_mm", "kinematics", "enclosed",
    ]  # fmt: skip

    exported = await client.get(
        f"{BASE}/definitions/export", headers=headers, params={"format": "json"}
    )
    assert exported.headers["content-disposition"].endswith('.json"')
    document = exported.json()
    assert document["types"][0]["models"] == [
        {"name": "K1C", "manufacturer": "Creality",
         "defaults": {"kinematics": "CoreXY"}},
    ]  # fmt: skip
    yaml_export = await client.get(f"{BASE}/definitions/export", headers=headers)
    back = await post(
        client, headers, "/definitions/import",
        files={"file": ("types.yaml", yaml_export.content)}, dry_run=False,
    )  # fmt: skip
    assert (back["created"], back["updated"], back["error_count"]) == (0, 0, 0)

    await post(client, headers, "/definitions/import", 422, text="- key: [unclosed")
    await post(client, headers, "/definitions/import", 422)


async def test_definitions_need_manage(client, db, normal_user_token_headers):
    await grant(db, "assets:read", "assets:write")
    await post(
        client, normal_user_token_headers, "/definitions/import", 403, text=TYPES
    )


async def test_master_data(client, headers):
    await client.put(
        f"{BASE}/field-sets/location",
        headers=headers,
        json={"field_definitions": [
            {"key": "floor", "label": "Floor", "type": "number"}]},
    )  # fmt: skip
    csv = (
        "Path;Kind;Floor;Colour\nHome / Office / Rack 1;rack;2;red\nHome / Lab;Room;;\n"
    )
    result = await post(
        client, headers, "/imports/master/locations", text=csv, dry_run=False
    )
    assert [(i["name"], i["action"]) for i in result["items"]] == [
        ("Home", "created"), ("Home / Office", "created"),
        ("Home / Office / Rack 1", "created"), ("Home / Lab", "created"),
    ]  # fmt: skip
    assert result["errors"] == [
        {"item": "Columns", "message": "Ignored unknown columns: Colour"}
    ]
    locations = (await client.get(f"{BASE}/locations", headers=headers)).json()
    rack = next(item for item in locations["data"] if item["name"] == "Rack 1")
    assert (rack["kind"], rack["extra_fields"]) == ("rack", {"floor": 2})
    again = await post(client, headers, "/imports/master/locations", text=csv)
    assert (again["created"], again["unchanged"]) == (0, 2)

    companies = """
- name: Creality
  roles: [manufacturer, Supplier]
  website: https://example.com
- {name: Broken, active: maybe}
"""
    result = await post(
        client, headers, "/imports/master/companies",
        text=companies, format="yaml", dry_run=False,
    )  # fmt: skip
    assert (result["created"], result["error_count"]) == (1, 1)
    assert "not yes or no" in result["errors"][0]["message"]

    people = "Name,Email,Company,Department\nAlex,alex@example.com,Hoster,IT\n"
    await post(client, headers, "/imports/master/people", text=people, dry_run=False)
    update = "Email,Department\nALEX@example.com,Ops\n"
    result = await post(
        client, headers, "/imports/master/people", text=update, dry_run=False
    )
    assert result["items"] == [{"kind": "person", "name": "Alex", "action": "updated"}]
    person = (await client.get(f"{BASE}/people", headers=headers)).json()["data"][0]
    assert (person["department"], person["company_id"] is not None) == ("Ops", True)

    # Export -> import round trip (xlsx)
    exported = await client.get(
        f"{BASE}/export/companies", headers=headers, params={"format": "xlsx"}
    )
    back = await post(
        client, headers, "/imports/master/companies",
        files={"file": ("companies.xlsx", exported.content)},
    )  # fmt: skip
    assert (back["created"], back["updated"], back["error_count"]) == (0, 0, 0)
    assert back["unchanged"] == 2  # Creality and Hoster


async def test_field_sets_in_definitions(client, headers):
    document = """
field_sets:
  service:
    - {key: port, label: Port, type: number}
  company:
    - {key: vat_id, label: VAT ID, type: text}
  unicorn: []
types: []
"""
    result = await post(
        client, headers, "/definitions/import", text=document, dry_run=False
    )
    assert (result["created"], result["error_count"]) == (2, 1)
    assert result["errors"][0]["item"] == "field_sets.unicorn"
    more = "field_sets:\n  service: [{key: tls, label: TLS, type: bool}]\n"
    result = await post(
        client, headers, "/definitions/import", text=more, dry_run=False
    )
    assert result["updated"] == 1
    fields = (await client.get(f"{BASE}/field-sets/service", headers=headers)).json()
    assert [f["key"] for f in fields["field_definitions"]] == ["port", "tls"]
    exported = await client.get(
        f"{BASE}/definitions/export", headers=headers, params={"format": "json"}
    )
    assert exported.json()["field_sets"]["company"] == [
        {"key": "vat_id", "label": "VAT ID"}
    ]
    await post(client, headers, "/definitions/import", 422, text="unknown: 1\n")


SERVICES = """
services:
  - key: netbox
    name: NetBox
    depends_on: [redis, {service: db, note: postgres}]
    part_of: docs
    runs_on: {asset: unraid.lan}
  - {key: redis, name: Redis, kind: technical, deployment: container,
     container_image: "redis:7", runs_on: {asset: Unraid}}
  - {key: db, name: Database, kind: technical}
  - {key: docs, name: Documentation, kind: business, catalog_visible: true}
  - {key: loop, name: Loop, depends_on: netbox, part_of: [docs]}
  - {key: bad, name: Bad, runs_on: {asset: Nowhere}}
"""


async def test_services_import(client, headers):
    kind = await create(client, headers, "/types", {"key": "srv", "name": "Server"})
    await create(client, headers, "", {"name": "Unraid", "type_id": kind["id"],
                                       "hostname": "unraid.lan"})  # fmt: skip
    dry = await post(client, headers, "/services/import", text=SERVICES)
    assert dry["created"] == 6 + 7  # services + relations
    assert [e["message"] for e in dry["errors"]] == ["Asset 'Nowhere' not found"]
    assert (await client.get(f"{BASE}/services", headers=headers)).json()["count"] == 0

    await post(client, headers, "/services/import", text=SERVICES, dry_run=False)
    again = await post(client, headers, "/services/import", text=SERVICES)
    assert (again["created"], again["updated"]) == (0, 0)
    # A cycle is refused: docs consists of netbox, netbox must not depend on docs
    cycle = "- {key: netbox, name: NetBox, depends_on: docs}\n"
    result = await post(client, headers, "/services/import", text=cycle)
    assert "cycle" in result["errors"][0]["message"]
    # Fields left out keep their values
    partial = "- {key: redis, name: Redis cache}\n"
    result = await post(
        client, headers, "/services/import", text=partial, dry_run=False
    )
    assert result["updated"] == 1
    redis = (
        await client.get(f"{BASE}/services", headers=headers, params={"q": "redis"})
    ).json()["data"][0]
    assert (redis["name"], redis["container_image"]) == ("Redis cache", "redis:7")

    exported = await client.get(f"{BASE}/services/export", headers=headers)
    assert exported.status_code == 200
    document = yaml.safe_load(exported.text)["services"]
    netbox = next(item for item in document if item["key"] == "netbox")
    assert netbox["depends_on"] == ["redis", {"service": "db", "note": "postgres"}]
    assert netbox["runs_on"] == [{"asset": "Unraid"}]
    back = await post(
        client, headers, "/services/import",
        files={"file": ("services.yaml", exported.content)},
    )  # fmt: skip
    assert (back["created"], back["updated"], back["error_count"]) == (0, 0, 0)


async def test_consumables_import(client, headers):
    csv = (
        "Name;Category;Unit;Minimum stock;Part number;Manufacturer;Stock: Home / Store;"
        "Stock: Home / Office\n"
        "Nozzle 0.4;nozzle;pcs;5;N-04;Creality;10;2\n"
        "PEI sheet;bed;pcs;;;;1;\n"
        "Broken;;;;;;-3;\n"
    )
    result = await post(client, headers, "/consumables/import", text=csv, dry_run=False)
    assert result["error_count"] == 1
    assert "whole number" in result["errors"][0]["message"]
    created = {
        (i["kind"], i["name"]) for i in result["items"] if i["action"] == "created"
    }
    assert {("consumable", "Nozzle 0.4"), ("location", "Home / Store"),
            ("company", "Creality")} <= created  # fmt: skip
    items = (await client.get(f"{BASE}/consumables", headers=headers)).json()["data"]
    nozzle = next(item for item in items if item["name"] == "Nozzle 0.4")
    assert nozzle["total"] == 12

    # Counted again: one inventory booking, matched by part number
    yaml_text = "- {name: Nozzle 0.4 mm, part_number: n-04, stock: {Home / Store: 7}}\n"
    result = await post(
        client, headers, "/consumables/import", text=yaml_text, format="yaml",
        dry_run=False,
    )  # fmt: skip
    assert result["items"][-1] == {
        "kind": "consumable", "name": "Nozzle 0.4 mm", "action": "updated",
    }  # fmt: skip
    history = (
        await client.get(
            f"{BASE}/consumables/{nozzle['id']}/movements", headers=headers
        )
    ).json()["data"]
    assert [(m["kind"], m["quantity_delta"]) for m in history][:1] == [("adjust", -3)]

    exported = await client.get(
        f"{BASE}/consumables/export", headers=headers, params={"format": "xlsx"}
    )
    back = await post(
        client, headers, "/consumables/import",
        files={"file": ("consumables.xlsx", exported.content)},
    )  # fmt: skip
    assert (back["created"], back["updated"], back["error_count"]) == (0, 0, 0)


async def test_field_groups(client, headers):
    document = """
types:
  - key: server
    name: Server
    fields:
      - {key: notes_url, label: Wiki, type: url}
      - {key: cpu, label: CPU, group: Hardware}
      - {key: ip, label: IP, group: Network}
      - {key: ram, label: RAM, type: number, group: Hardware}
      - {key: blank, label: Blank, group: "  "}
"""
    await post(client, headers, "/definitions/import", text=document, dry_run=False)
    kind = (await client.get(f"{BASE}/types", headers=headers)).json()["data"][0]
    assert [f["group"] for f in kind["field_definitions"]] == [
        None, "Hardware", "Network", "Hardware", None,
    ]  # fmt: skip
    exported = await client.get(
        f"{BASE}/definitions/export", headers=headers, params={"format": "json"}
    )
    fields = exported.json()["types"][0]["fields"]
    assert fields[1] == {"key": "cpu", "label": "CPU", "group": "Hardware"}
    assert "group" not in fields[0]
    # Export columns: without category first, then by category
    await create(client, headers, "", {"name": "Box", "type_id": kind["id"]})
    table = await client.get(
        BASE + "/export", headers=headers, params={"format": "csv"}
    )
    header = table.text.lstrip("﻿").splitlines()[0].split(",")
    assert header[-5:] == ["Wiki", "Blank", "CPU", "RAM", "IP"]

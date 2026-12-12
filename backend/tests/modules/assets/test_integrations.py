"""Paperless documents, NetBox and Wazuh links on assets, against fake APIs."""

import uuid

import httpx2 as httpx
import pytest

from app.integrations.forgejo.config import get_settings as forgejo_settings
from app.integrations.homeassistant.config import get_settings as ha_settings
from app.integrations.netbox.config import get_settings as netbox_settings
from app.integrations.paperless.config import get_settings as paperless_settings
from app.integrations.wazuh.config import get_settings as wazuh_settings
from app.modules.assets.schemas import AssetUpdate
from tests.integrations.fakes import configure, mock_http
from tests.integrations.test_netbox import DEVICE, VM, netbox_api
from tests.integrations.test_paperless import paperless_api
from tests.integrations.test_wazuh import configure as configure_wazuh
from tests.integrations.test_wazuh import wazuh_api
from tests.modules.assets.test_assets import ALL, BASE, create, grant
from tests.modules.assets.test_attachments import path, setup_assets

pytestmark = pytest.mark.anyio


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


@pytest.fixture
def no_integrations(monkeypatch):
    for settings, prefix in ((paperless_settings(), "PAPERLESS"),
                             (netbox_settings(), "NETBOX")):  # fmt: skip
        configure(monkeypatch, settings, prefix, None, token=None)
    monkeypatch.setattr(ha_settings(), "HOMEASSISTANT_URL", None)
    monkeypatch.setattr(forgejo_settings(), "FORGEJO_URL", None)
    monkeypatch.setattr(wazuh_settings(), "WAZUH_URL", None)


@pytest.mark.usefixtures("no_integrations")
async def test_paperless_documents(client, headers, monkeypatch):
    _model, first, second = await setup_assets(client, headers)
    search = f"{BASE}/paperless/documents"
    attach = path("asset", first["id"], "documents") + "/paperless"
    assert (await client.get(search, headers=headers)).status_code == 409
    listed = (await client.get("/api/v1/integrations/", headers=headers)).json()
    assert {item["key"]: item["configured"] for item in listed} == {
        "forgejo": False, "github": True, "homeassistant": False, "netbox": False,
        "paperless": False, "wazuh": False,
    }  # fmt: skip

    configure(monkeypatch, paperless_settings(), "PAPERLESS", "http://paperless:8000")
    seen = []
    mock_http(monkeypatch, paperless_api(seen))
    found = (await client.get(search, headers=headers, params={"q": "nas"})).json()
    assert [item["id"] for item in found["data"]] == [7, 8]
    assert found["data"][0]["attached_document_id"] is None

    document = await create(client, headers, attach.removeprefix(BASE),
                            {"paperless_document_id": 7, "document_type": "invoice"})  # fmt: skip
    assert document["storage"] == "paperless"
    assert document["title"] == "Invoice NAS"
    assert document["document_date"] == "2025-03-04"
    assert document["url"] == "http://paperless:8000/documents/7/details"
    # Known document: attached again, not duplicated
    again = await create(
        client, headers,
        path("asset", second["id"], "documents").removeprefix(BASE) + "/paperless",
        {"paperless_document_id": 7},
    )  # fmt: skip
    assert again["id"] == document["id"]
    await create(client, headers, attach.removeprefix(BASE),
                 {"paperless_document_id": 7}, 409)  # fmt: skip
    await create(client, headers, attach.removeprefix(BASE),
                 {"paperless_document_id": 99}, 404)  # fmt: skip
    found = (await client.get(search, headers=headers)).json()
    assert found["data"][0]["attached_document_id"] == document["id"]

    content = await client.get(
        f"{BASE}/documents/{document['id']}/content", headers=headers
    )
    assert content.status_code == 200
    assert content.content.startswith(b"%PDF")
    assert content.headers["content-disposition"].startswith("attachment;")
    thumb = await client.get(
        f"{BASE}/documents/{document['id']}/thumbnail", headers=headers
    )
    assert thumb.headers["content-type"] == "image/webp"

    refreshed = await client.post(
        f"{BASE}/documents/{document['id']}/refresh", headers=headers
    )
    assert refreshed.json()["link_count"] == 2

    def unreachable(_request):
        raise httpx.ConnectError("down")

    mock_http(monkeypatch, unreachable)
    failed = await client.get(
        f"{BASE}/documents/{document['id']}/content", headers=headers
    )
    assert failed.status_code == 502
    assert "Paperless is unreachable" in failed.json()["detail"]
    # The listing works without Paperless
    docs = (await client.get(path("asset", first["id"], "documents"),
                             headers=headers)).json()  # fmt: skip
    assert [item["paperless_document_id"] for item in docs["data"]] == [7]


@pytest.mark.usefixtures("no_integrations")
async def test_paperless_search_needs_write(client, db, normal_user_token_headers):
    await grant(db, "assets:read")
    response = await client.get(
        f"{BASE}/paperless/documents", headers=normal_user_token_headers
    )
    assert response.status_code == 403


@pytest.mark.usefixtures("no_integrations")
async def test_netbox_links(client, headers, monkeypatch):
    kind = await create(client, headers, "/types", {"key": "srv", "name": "Server"})
    assert (await client.get(f"{BASE}/links/sources", headers=headers)).json() == []
    configure(monkeypatch, netbox_settings(), "NETBOX", "http://netbox:8080",
              public="https://netbox.example.com")  # fmt: skip
    mock_http(monkeypatch, netbox_api([]))
    assert (await client.get(f"{BASE}/links/sources", headers=headers)).json() == [{
        "system": "netbox", "label": "NetBox",
        "object_types": [{"key": "device", "label": "Device"},
                         {"key": "virtual_machine", "label": "Virtual machine"},
                         {"key": "service", "label": "Service"}],
        "master_data": True,
    }]  # fmt: skip

    params = {"system": "netbox", "object_type": "device", "q": "nas"}
    found = (await client.get(f"{BASE}/links/inventory", headers=headers,
                              params=params)).json()  # fmt: skip
    assert found["data"][0]["name"] == "nas01"
    assert found["data"][0]["link_id"] is None

    result = await create(client, headers, "/links/inventory/record", {
        "system": "netbox", "object_type": "device",
        "items": [{"external_id": "12", "type_id": kind["id"]}],
    }, 200)  # fmt: skip
    assert result["errors"] == []
    [nas] = result["created"]
    assert nas["target_name"] == "nas01"
    assert nas["url"] == "https://netbox.example.com/dcim/devices/12/"
    assert nas["details"]["serial"] == "SN-1"
    assert nas["details"]["location"] == "Home / Rack A"
    asset = (await client.get(f"{BASE}/{nas['asset_id']}", headers=headers)).json()
    assert (asset["serial_number"], asset["asset_tag"], asset["status"]) == (
        "SN-1", "INV-9", "in_use",
    )  # fmt: skip
    found = (await client.get(f"{BASE}/links/inventory", headers=headers,
                              params=params)).json()  # fmt: skip
    assert found["data"][0]["linked_to"] == "nas01"
    await create(client, headers, "/links/inventory", {
        "system": "netbox", "object_type": "device", "external_id": "12",
        "asset_id": nas["asset_id"],
    }, 409)  # fmt: skip

    vm_asset = await create(client, headers, "", {"name": "HA", "type_id": kind["id"]})
    vm = await create(client, headers, "/links/inventory", {
        "system": "netbox", "object_type": "virtual_machine", "external_id": "3",
        "asset_id": vm_asset["id"],
    })  # fmt: skip
    assert vm["name"] == "ha-vm" and vm["details"]["active"] is False
    await create(client, headers, "/links/inventory", {
        "system": "netbox", "object_type": "cable", "external_id": "1",
        "asset_id": vm_asset["id"],
    }, 422)  # fmt: skip
    await create(client, headers, "/links/inventory", {
        "system": "nothing", "object_type": "device", "external_id": "1",
        "asset_id": vm_asset["id"],
    }, 404)  # fmt: skip

    # Listing refreshes: renamed in NetBox, then deleted
    monkeypatch.setitem(DEVICE, "name", "nas01-renamed")
    links = f"{BASE}/links"
    listed = (await client.get(links, headers=headers,
                               params={"asset_id": nas["asset_id"]})).json()  # fmt: skip
    assert listed["data"][0]["name"] == "nas01-renamed"
    assert listed["data"][0]["label"] == "NetBox device"

    def unreachable(_request):
        raise httpx.ConnectError("down")

    mock_http(monkeypatch, unreachable)
    listed = (await client.get(links, headers=headers,
                               params={"asset_id": nas["asset_id"]})).json()  # fmt: skip
    assert listed["data"][0]["name"] == "nas01-renamed"
    assert listed["data"][0]["missing"] is False

    mock_http(monkeypatch, lambda request: httpx.Response(404))
    listed = (await client.get(links, headers=headers,
                               params={"asset_id": nas["asset_id"]})).json()  # fmt: skip
    assert listed["data"][0]["missing"] is True
    history = (await client.get(f"{BASE}/{nas['asset_id']}/events",
                                headers=headers)).json()  # fmt: skip
    assert any("NetBox device nas01-renamed was deleted" in (item["note"] or "")
               for item in history["data"])  # fmt: skip
    assert VM["id"] == 3


@pytest.mark.usefixtures("no_integrations")
async def test_netbox_master_data_and_batch(client, headers, monkeypatch):
    configure(monkeypatch, netbox_settings(), "NETBOX", "http://netbox:8080")
    mock_http(monkeypatch, netbox_api([]))
    server = await create(client, headers, "/types", {"key": "srv", "name": "Server"})
    lxc = await create(client, headers, "/types", {"key": "lxc", "name": "Container"})
    await create(client, headers, "/companies", {"name": "synology"})

    preview = (await client.get(f"{BASE}/links/inventory/master",
                                params={"system": "netbox"}, headers=headers)).json()  # fmt: skip
    assert [(item["path"], item["kind"], item["exists"]) for item in preview["locations"]] == [
        ("Home", "site", False), ("Home / Basement", "location", False),
        ("Home / Basement / Server room", "location", False),
        ("Home / Basement / Server room / Rack A", "rack", False),
    ]  # fmt: skip
    synology = next(
        item for item in preview["manufacturers"] if item["name"] == "Synology"
    )
    assert (synology["devices"], synology["exists"], synology["is_manufacturer"]) == (
        1, True, False,
    )  # fmt: skip

    master = "/links/inventory/master"
    chosen = {"system": "netbox",
              "locations": ["Home / Basement / Server room / Rack A"],
              "manufacturers": ["Synology", "Samsung"]}  # fmt: skip
    dry = await create(client, headers, master, chosen, 200)
    assert dry["dry_run"] is True
    assert (dry["created"], dry["updated"]) == (5, 1)  # 4 locations, Samsung; synology
    assert (await client.get(f"{BASE}/locations", headers=headers)).json()["count"] == 0
    done = await create(client, headers, master, {**chosen, "dry_run": False}, 200)
    assert (done["created"], done["updated"]) == (5, 1)
    locations = (await client.get(f"{BASE}/locations", headers=headers)).json()["data"]
    assert {item["name"]: item["kind"] for item in locations} == {
        "Home": "site", "Basement": "other", "Server room": "other", "Rack A": "rack",
    }  # fmt: skip
    rack = next(item for item in locations if item["name"] == "Rack A")
    companies = (await client.get(f"{BASE}/companies", headers=headers)).json()["data"]
    assert sorted(item["name"] for item in companies) == ["Samsung", "synology"]
    again = await create(client, headers, master, {**chosen, "dry_run": False}, 200)
    assert again["created"] == 0
    preview = (await client.get(f"{BASE}/links/inventory/master",
                                params={"system": "netbox"}, headers=headers)).json()  # fmt: skip
    assert all(item["exists"] for item in preview["locations"])

    record = "/links/inventory/record"
    result = await create(client, headers, record, {
        "system": "netbox", "object_type": "device",
        "items": [{"external_id": "12", "type_id": server["id"]},
                  {"external_id": "99", "type_id": server["id"]},
                  {"external_id": "12", "type_id": server["id"]}],
    }, 200)  # fmt: skip
    assert [item["name"] for item in result["created"]] == ["nas01"]
    assert [(item["external_id"], item["message"][:14]) for item in result["errors"]] == [
        ("99", "Not found in N"), ("12", "Already linked"),
    ]  # fmt: skip
    nas = (await client.get(f"{BASE}/{result['created'][0]['asset_id']}",
                            headers=headers)).json()  # fmt: skip
    assert nas["location_id"] == rack["id"]
    assert nas["model_name"] == "DS920+"
    assert nas["manufacturer_name"].lower() == "synology"

    vm = await create(client, headers, record, {
        "system": "netbox", "object_type": "virtual_machine",
        "items": [{"external_id": "3", "type_id": lxc["id"]}],
    }, 200)  # fmt: skip
    vm_asset = vm["created"][0]["asset_id"]
    home = next(item for item in locations if item["name"] == "Home")
    vm_data = (await client.get(f"{BASE}/{vm_asset}", headers=headers)).json()
    assert (vm_data["type_id"], vm_data["location_id"], vm_data["hostname"]) == (
        lxc["id"], home["id"], "ha-vm",
    )  # fmt: skip

    # Services run on their linked hosts
    services = await create(client, headers, record, {
        "system": "netbox", "object_type": "service",
        "items": [{"external_id": "5"}, {"external_id": "6"}],
    }, 200)  # fmt: skip
    assert services["errors"] == [] and services["notes"] == []
    smb = services["created"][0]
    relations = (await client.get(f"{BASE}/relations",
                                  params={"item_id": smb["service_id"]},
                                  headers=headers)).json()  # fmt: skip
    assert [(item["kind"], item["target"]["name"]) for item in relations["data"]] == [
        ("runs_on", "nas01"),
    ]  # fmt: skip
    service = (await client.get(f"{BASE}/services/{smb['service_id']}",
                                headers=headers)).json()  # fmt: skip
    assert (service["kind"], service["description"]) == (
        "technical",
        "File shares\nTCP 445",
    )


@pytest.mark.usefixtures("no_integrations")
async def test_wazuh_agents(client, headers, monkeypatch):
    configure_wazuh(monkeypatch)
    mock_http(monkeypatch, wazuh_api([]))
    kind = await create(client, headers, "/types",
                        {"key": "workstation", "name": "Workstation"})  # fmt: skip
    sources = (await client.get(f"{BASE}/links/sources", headers=headers)).json()
    assert sources == [{"system": "wazuh", "label": "Wazuh", "master_data": False,
                        "object_types": [{"key": "agent", "label": "Agent"}]}]  # fmt: skip
    # The same machine already recorded (e.g. the other system of a dual boot)
    await create(client, headers, "", {"name": "Office PC", "type_id": kind["id"],
                                       "serial_number": "sn-office"})  # fmt: skip
    params = {"system": "wazuh", "object_type": "agent"}
    found = (await client.get(f"{BASE}/links/inventory", headers=headers,
                              params=params)).json()["data"]  # fmt: skip
    office = next(item for item in found if item["external_id"] == "001")
    assert (office["same_serial"], office["hostname"], office["version"]) == (
        "Office PC", "OFFICE-PC", "v4.14.3",
    )  # fmt: skip
    assert office["last_seen_at"].startswith("2026-06-07")

    result = await create(client, headers, "/links/inventory/record", {
        "system": "wazuh", "object_type": "agent",
        "items": [{"external_id": "001", "type_id": kind["id"]}],
    }, 200)  # fmt: skip
    [link] = result["created"]
    assert link["label"] == "Wazuh agent"
    assert link["details"]["platform"] == "Microsoft Windows 11 Pro 10.0.26200"
    assert link["details"]["last_seen_at"].startswith("2026-06-07")
    asset = (await client.get(f"{BASE}/{link['asset_id']}", headers=headers)).json()
    assert (asset["name"], asset["hostname"], asset["serial_number"],
            asset["status"]) == ("pc-office", "OFFICE-PC", "SN-OFFICE", "in_use")  # fmt: skip
    assert "Ryzen 9 (24 cores), 64 GB RAM" in asset["notes"]


@pytest.mark.usefixtures("no_integrations")
async def test_wazuh_fill_inventory_and_vulnerabilities(client, headers, monkeypatch):
    configure_wazuh(monkeypatch)
    mock_http(monkeypatch, wazuh_api([]))
    kind = await create(client, headers, "/types", {"key": "srv", "name": "Server"})
    # Hostname set by hand stays; empty serial number is filled in on linking
    host = await create(client, headers, "", {"name": "Hypervisor", "type_id": kind["id"],
                                              "hostname": "pve-by-hand"})  # fmt: skip
    link = await create(client, headers, "/links/inventory", {
        "system": "wazuh", "object_type": "agent", "external_id": "001",
        "asset_id": host["id"],
    })  # fmt: skip
    assert link["host_inventory"] is True
    asset = (await client.get(f"{BASE}/{host['id']}", headers=headers)).json()
    assert (asset["serial_number"], asset["hostname"]) == ("SN-OFFICE", "pve-by-hand")
    history = (await client.get(f"{BASE}/{host['id']}/events", headers=headers)).json()
    assert any("filled in serial number" in (item["note"] or "")
               for item in history["data"])  # fmt: skip

    # Fill again later: nothing left; after clearing the serial number it returns
    fill = f"/links/{link['id']}/fill"
    assert (await create(client, headers, fill, {}, 200))["filled"] == []
    fields = {key: asset[key] for key in AssetUpdate.model_fields if key in asset}
    changed = await client.put(f"{BASE}/{host['id']}", headers=headers,
                               json={**fields, "serial_number": None})  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert (await create(client, headers, fill, {}, 200))["filled"] == ["serial number"]

    overview = (await client.get(f"{BASE}/links/{link['id']}/host-inventory",
                                 headers=headers)).json()  # fmt: skip
    assert overview["lists"][0] == {"key": "packages", "label": "Packages"}
    assert overview["summary"] == {"critical": 0, "high": 1, "medium": 0, "low": 0,
                                   "other": 0, "total": 1}  # fmt: skip
    vulns = (await client.get(f"{BASE}/links/{link['id']}/vulnerabilities",
                              headers=headers)).json()  # fmt: skip
    assert [item["id"] for item in vulns["items"]] == ["CVE-2026-3"]
    bad = await client.get(f"{BASE}/links/{link['id']}/vulnerabilities",
                           params={"severity": "urgent"}, headers=headers)  # fmt: skip
    assert bad.status_code == 422

    # A second host (agent 003) on another asset; the list shows counts per asset
    other = await create(
        client, headers, "", {"name": "Proxmox", "type_id": kind["id"]}
    )
    second = await create(client, headers, "/links/inventory", {
        "system": "wazuh", "object_type": "agent", "external_id": "003",
        "asset_id": other["id"],
    })  # fmt: skip
    packages = (await client.get(f"{BASE}/links/{second['id']}/host-inventory/packages",
                                 params={"q": "ssl"}, headers=headers)).json()  # fmt: skip
    assert [row["name"] for row in packages["rows"]] == ["libssl3", "openssl"]
    summary = (
        await client.get(f"{BASE}/vulnerability-summary", headers=headers)
    ).json()
    assert {item["asset_id"]: item["summary"]["total"] for item in summary} == {
        host["id"]: 1, other["id"]: 2,
    }  # fmt: skip
    assert (await client.get(f"{BASE}/links/{second['id']}/host-inventory/nothing",
                             headers=headers)).status_code == 404  # fmt: skip

    # Internal links have no host inventory
    missing = await client.get(f"{BASE}/links/{uuid.uuid4()}/host-inventory",
                               headers=headers)  # fmt: skip
    assert missing.status_code == 404


@pytest.mark.usefixtures("no_integrations")
async def test_specs_into_custom_fields_and_sync(client, headers, monkeypatch):
    configure_wazuh(monkeypatch)
    mock_http(monkeypatch, wazuh_api([]))
    kind = await create(client, headers, "/types", {
        "key": "srv", "name": "Server", "field_definitions": [
            {"key": "cpu", "label": "CPU", "type": "text"},
            {"key": "ram_gb", "label": "RAM", "type": "number", "unit": "GB"},
            {"key": "os", "label": "OS", "type": "select",
             "options": ["Proxmox", "Debian", "Other"]},
            {"key": "storage", "label": "Storage", "type": "text"},
        ],
    })  # fmt: skip
    host = await create(client, headers, "", {
        "name": "pve", "type_id": kind["id"], "extra_fields": {"cpu": "set by hand"},
    })  # fmt: skip
    office = await create(
        client, headers, "", {"name": "Office", "type_id": kind["id"]}
    )
    for asset, agent in ((host, "003"), (office, "001")):
        await create(client, headers, "/links/inventory", {
            "system": "wazuh", "object_type": "agent", "external_id": agent,
            "asset_id": asset["id"],
        })  # fmt: skip
    read = lambda asset: client.get(f"{BASE}/{asset['id']}", headers=headers)  # noqa: E731
    pve = (await read(host)).json()
    # Hand-set CPU stays; Proxmox found by its package; no memory reported
    assert pve["extra_fields"] == {"cpu": "set by hand", "os": "Proxmox"}
    windows = (await read(office)).json()
    # 64 GiB; Windows is no option and "Other" is never chosen
    assert windows["extra_fields"] == {"cpu": "Ryzen 9", "ram_gb": 64}

    # Clear the office PC's fields; the sync reports, then fills them in
    fields = {key: windows[key] for key in AssetUpdate.model_fields if key in windows}
    cleared = await client.put(f"{BASE}/{office['id']}", headers=headers, json={
        **fields, "extra_fields": {}, "serial_number": None, "hostname": None,
    })  # fmt: skip
    assert cleared.status_code == 200, cleared.text
    sync = "/links/inventory/sync"
    dry = await create(client, headers, sync, {}, 200)
    assert (dry["dry_run"], dry["updated"], dry["unchanged"]) == (True, 1, 1)
    assert dry["items"][0]["name"] == "Office: serial number, host name, CPU, RAM"
    assert (await read(office)).json()["extra_fields"] == {}
    done = await create(
        client, headers, sync, {"system": "wazuh", "dry_run": False}, 200
    )
    assert done["updated"] == 1
    synced = (await read(office)).json()
    assert (synced["serial_number"], synced["extra_fields"]["ram_gb"]) == (
        "SN-OFFICE",
        64,
    )
    again = await create(client, headers, sync, {"dry_run": False}, 200)
    assert (again["updated"], again["unchanged"]) == (0, 2)

    # An unreachable inventory is reported per link, nothing breaks
    def down(_request):
        raise httpx.ConnectError("down")

    mock_http(monkeypatch, down)
    failed = await create(client, headers, sync, {}, 200)
    assert failed["error_count"] == 2
    assert "unreachable" in failed["errors"][0]["message"]

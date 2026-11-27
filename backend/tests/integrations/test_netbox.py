import httpx2 as httpx
import pytest

from app.core.exceptions import DomainError
from app.integrations.netbox import client
from app.integrations.netbox.api import auth_header
from app.integrations.netbox.config import get_settings
from tests.integrations.fakes import configure, mock_http

pytestmark = pytest.mark.anyio

DEVICE = {
    "id": 12, "name": "nas01", "serial": "SN-1", "asset_tag": "INV-9",
    "status": {"value": "active", "label": "Active"},
    "role": {"id": 1, "name": "Storage"},
    "device_type": {"model": "DS920+", "manufacturer": {"name": "Synology"}},
    "site": {"name": "Home"}, "rack": {"name": "Rack A"},
    "primary_ip": {"address": "10.0.0.10/24"},
}  # fmt: skip
VM = {
    "id": 3, "name": "ha-vm", "status": {"value": "offline"},
    "cluster": {"name": "pve"}, "primary_ip": None,
    "platform": {"name": "Proxmox LXC"}, "site": {"name": "Home"},
}  # fmt: skip
SERVICES = [
    # NetBox 4.3+: parent object fields
    {
        "id": 5,
        "name": "SMB",
        "protocol": {"value": "tcp"},
        "ports": [445],
        "parent_object_type": "dcim.device",
        "parent_object_id": 12,
        "parent": {"id": 12, "name": "nas01"},
        "description": "File shares",
    },
    # Older NetBox: device / virtual_machine
    {
        "id": 6,
        "name": "Home Assistant",
        "protocol": {"value": "tcp"},
        "ports": [8123],
        "virtual_machine": {"id": 3, "name": "ha-vm"},
    },
]
SITES = [{"id": 1, "name": "Home", "device_count": 2}]
LOCATIONS = [
    {"id": 1, "name": "Basement", "site": {"id": 1}, "parent": None},
    {"id": 2, "name": "Server room", "site": {"id": 1}, "parent": {"id": 1}},
]
RACKS = [
    {
        "id": 1,
        "name": "Rack A",
        "site": {"id": 1},
        "location": {"id": 2},
        "device_count": 1,
    }
]
MANUFACTURERS = [
    {"id": 1, "name": "Synology", "devicetype_count": 3, "moduletype_count": 0},
    {"id": 2, "name": "Ubiquiti", "devicetype_count": 180, "platform_count": 1},
    {"id": 3, "name": "Samsung", "moduletype_count": 2},
    {"id": 4, "name": "Cisco", "devicetype_count": 400},
]
MODULES = [
    {"id": 1, "module_type": {"model": "990 PRO", "manufacturer": {"name": "Samsung"}}}
]
ITEMS = [{"id": 1, "name": "RAM", "manufacturer": {"name": "Samsung"}}]
LISTS = {
    "/api/dcim/sites/": SITES, "/api/dcim/locations/": LOCATIONS,
    "/api/dcim/racks/": RACKS, "/api/dcim/manufacturers/": MANUFACTURERS,
    "/api/ipam/services/": SERVICES, "/api/dcim/modules/": MODULES,
    "/api/dcim/inventory-items/": ITEMS,
}  # fmt: skip


def netbox_api(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params),
                     request.headers.get("authorization")))  # fmt: skip
        path = request.url.path
        if path == "/api/status/":
            return httpx.Response(200, json={"netbox-version": "4.4.1"})
        if path == "/api/dcim/devices/":
            return httpx.Response(
                200, json={"count": 1, "next": None, "results": [DEVICE]}
            )
        if path == "/api/dcim/devices/12/":
            return httpx.Response(200, json=DEVICE)
        if path in LISTS:
            return httpx.Response(200, json={"count": len(LISTS[path]), "next": None,
                                             "results": LISTS[path]})  # fmt: skip
        for service in SERVICES:
            if path == f"/api/ipam/services/{service['id']}/":
                return httpx.Response(200, json=service)
        if path == "/api/virtualization/virtual-machines/3/":
            return httpx.Response(200, json=VM)
        return httpx.Response(404, json={"detail": "Not found."})

    return handler


def test_token_header():
    assert auth_header("abc") == "Token abc"
    assert auth_header("nbt_key.secret") == "Bearer nbt_key.secret"


async def test_netbox_client(monkeypatch):
    configure(monkeypatch, get_settings(), "NETBOX", "http://netbox:8080")
    seen = []
    mock_http(monkeypatch, netbox_api(seen))
    netbox = await client()
    assert await netbox.version() == "4.4.1"

    [device] = await netbox.search("device", "nas", 10)
    assert seen[-1][1] == {"limit": "10", "ordering": "name", "q": "nas"}
    assert seen[-1][2] == "Token secret"
    assert device.model_dump(exclude={"url", "hostname", "version", "last_seen_at", "specs"}) == {
        "object_type": "device", "external_id": "12", "name": "nas01",
        "detail": "Storage", "model": "DS920+", "manufacturer": "Synology",
        "serial": "SN-1", "asset_tag": "INV-9", "status": "active", "active": True,
        "location": "Home / Rack A", "address": "10.0.0.10/24", "platform": None,
        "location_path": ["Home", "Rack A"], "parent_object_type": None,
        "parent_external_id": None, "protocol": None, "ports": [],
        "description": None,
    }  # fmt: skip
    assert device.url == "http://netbox:8080/dcim/devices/12/"

    vm = await netbox.get("virtual_machine", "3")
    assert (vm.active, vm.location, vm.detail) == (
        False,
        "Home / pve",
        "Virtual machine",
    )
    assert (vm.platform, vm.location_path) == ("Proxmox LXC", ["Home"])

    smb, ha = [await netbox.get("service", str(item["id"])) for item in SERVICES]
    assert (smb.parent_object_type, smb.parent_external_id) == ("device", "12")
    assert (smb.detail, smb.location, smb.ports) == ("TCP 445", "on nas01", [445])
    assert (ha.parent_object_type, ha.parent_external_id) == ("virtual_machine", "3")

    paths = {(tuple(item.path), item.kind, item.devices)
             for item in await netbox.locations()}  # fmt: skip
    assert paths == {
        (("Home",), "site", 2), (("Home", "Basement"), "location", None),
        (("Home", "Basement", "Server room"), "location", None),
        (("Home", "Basement", "Server room", "Rack A"), "rack", 1),
    }  # fmt: skip
    usage = {item.name: (item.devices, item.components, item.types, item.platforms)
             for item in await netbox.manufacturers()}  # fmt: skip
    assert usage == {
        "Cisco": (0, 0, 400, 0), "Samsung": (0, 2, 2, 0),
        "Synology": (1, 0, 3, 0), "Ubiquiti": (0, 0, 180, 1),
    }  # fmt: skip
    for object_type, external_id in (("device", "99"), ("device", "x")):
        with pytest.raises(DomainError) as missing:
            await netbox.get(object_type, external_id)
        assert missing.value.status_code == 404
    with pytest.raises(DomainError) as unknown:
        await netbox.search("cable", None, 1)
    assert unknown.value.status_code == 422


def test_vm_specs():
    from app.integrations.netbox.api import _specs

    assert _specs({"vcpus": 2.0, "memory": 4096, "disk": 2080768,
                   "platform": {"name": "Debian 12"}}, "virtual_machine") == {
        "os": "Debian 12", "vcpu": 2, "ram_gb": 4, "disk_gb": 2032,
    }  # fmt: skip
    assert _specs({"vcpus": 0.5, "memory": 1536}, "virtual_machine") == {
        "vcpu": 0.5, "ram_gb": 1.5,
    }  # fmt: skip
    assert _specs({"vcpus": 4, "platform": None}, "device") == {}

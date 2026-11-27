"""NetBox REST client: devices, virtual machines, services and master data
(sites, locations, racks, manufacturers). Read-only."""

import collections
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, request_json
from app.integrations.contracts import (
    InventoryCatalog,
    InventoryLocation,
    InventoryManufacturer,
    InventoryRecord,
    InventorySource,
)
from app.integrations.netbox.settings import NetBoxConfig, netbox_config

LABEL = "NetBox"
# API path and web path per object type.
PATHS = {
    "device": ("/api/dcim/devices/", "/dcim/devices/"),
    "virtual_machine": (
        "/api/virtualization/virtual-machines/",
        "/virtualization/virtual-machines/",
    ),
    "service": ("/api/ipam/services/", "/ipam/services/"),
}
# Statuses that count as not in operation.
INACTIVE = {"offline", "decommissioning", "inventory", "planned", "failed"}
# Service parents: NetBox 4.3+ `parent_object_type`, older device/VM fields.
PARENT_TYPES = {
    "dcim.device": "device",
    "virtualization.virtualmachine": "virtual_machine",
}
PAGE = 500
# Master data read at most (sites, locations, racks, manufacturers each).
MAX_ITEMS = 5000


def _name(value: Any, key: str = "name") -> str | None:
    if isinstance(value, dict):
        found = value.get(key) or value.get("display")
        return str(found) if found else None
    return None


def _id(value: Any) -> int | None:
    if isinstance(value, dict) and isinstance(value.get("id"), int):
        return int(value["id"])
    return None


def auth_header(token: str) -> str:
    """NetBox 4.5+ v2 tokens (`nbt_…`) use Bearer, older ones `Token`."""
    return f"Bearer {token}" if token.startswith("nbt_") else f"Token {token}"


def _parent(item: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    """Object type, id and name of the device or VM a service runs on."""
    kind = PARENT_TYPES.get(str(item.get("parent_object_type") or ""))
    parent_id = item.get("parent_object_id")
    if kind and isinstance(parent_id, int):
        return kind, str(parent_id), _name(item.get("parent"))
    for key, object_type in (
        ("device", "device"),
        ("virtual_machine", "virtual_machine"),
    ):
        found = _id(item.get(key))
        if found is not None:
            return object_type, str(found), _name(item.get(key))
    return None, None, None


def _number(value: Any, divide: int = 1) -> int | float | None:
    """A whole number when it is one (4.0 vCPUs → 4), else one decimal."""
    if not isinstance(value, int | float) or isinstance(value, bool) or value <= 0:
        return None
    result = round(value / divide, 1)
    return int(result) if result == int(result) else result


def _specs(item: dict[str, Any], object_type: str) -> dict[str, str | int | float]:
    """Platform as operating system; VMs also vCPUs, memory and disk
    (NetBox keeps both in MB)."""
    specs: dict[str, str | int | float | None] = {"os": _name(item.get("platform"))}
    if object_type == "virtual_machine":
        specs |= {
            "vcpu": _number(item.get("vcpus")),
            "ram_gb": _number(item.get("memory"), 1024),
            "disk_gb": _number(item.get("disk"), 1024),
        }
    return {key: value for key, value in specs.items() if value is not None}


class NetBox:
    object_types = {
        "device": "Device",
        "virtual_machine": "Virtual machine",
        "service": "Service",
    }

    def __init__(self, url: str, web_base: str, token: str, timeout: float):
        self.base = url
        self.web_base = web_base
        self.headers = {
            "Authorization": auth_header(token),
            "Accept": "application/json",
        }
        self.timeout = timeout

    async def _request(self, path: str, **params: Any) -> Any:
        return await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers=self.headers,
            params=params or None,
        )

    async def _all(self, path: str) -> list[dict[str, Any]]:
        """All objects of a list endpoint (paged, at most MAX_ITEMS)."""
        items: list[dict[str, Any]] = []
        while len(items) < MAX_ITEMS:
            data = await self._request(path, limit=PAGE, offset=len(items))
            results = data.get("results") if isinstance(data, dict) else None
            page = [item for item in results or [] if isinstance(item, dict)]
            items.extend(page)
            if len(page) < PAGE or not data.get("next"):
                break
        return items[:MAX_ITEMS]

    async def version(self) -> str | None:
        data = await self._request("/api/status/")
        return str(data.get("netbox-version")) if isinstance(data, dict) else None

    def _paths(self, object_type: str) -> tuple[str, str]:
        try:
            return PATHS[object_type]
        except KeyError:
            raise DomainError(
                status_code=422, detail=f"Unknown NetBox object type {object_type}"
            ) from None

    def _service(self, item: dict[str, Any], web: str) -> InventoryRecord:
        protocol = item.get("protocol")
        protocol_value = (
            protocol.get("value") if isinstance(protocol, dict) else protocol
        )
        ports = [port for port in item.get("ports") or [] if isinstance(port, int)]
        parent_type, parent_id, parent_name = _parent(item)
        port_text = ", ".join(str(port) for port in ports)
        return InventoryRecord(
            object_type="service",
            external_id=str(item["id"]),
            name=str(item.get("name") or item.get("display") or f"#{item['id']}"),
            detail=" ".join(
                filter(None, (str(protocol_value or "").upper(), port_text))
            )
            or None,
            location=f"on {parent_name}" if parent_name else None,
            url=f"{self.web_base}{web}{item['id']}/",
            parent_object_type=parent_type,
            parent_external_id=parent_id,
            protocol=str(protocol_value) if protocol_value else None,
            ports=ports,
            description=item.get("description") or None,
        )

    def _record(self, object_type: str, item: Any) -> InventoryRecord:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int):
            raise IntegrationError(f"{LABEL} returned an unexpected object")
        _, web = self._paths(object_type)
        if object_type == "service":
            return self._service(item, web)
        status = item.get("status")
        status_value = status.get("value") if isinstance(status, dict) else None
        role = _name(item.get("role")) or _name(item.get("device_role"))
        site = _name(item.get("site"))
        primary = item.get("primary_ip")
        if object_type == "device":
            device_type = item.get("device_type")
            model = _name(device_type, "model")
            manufacturer = (
                _name(device_type.get("manufacturer"))
                if isinstance(device_type, dict)
                else None
            )
            path = [site, _name(item.get("location")), _name(item.get("rack"))]
            place = [site, _name(item.get("rack"))]
            detail = role
        else:
            model = manufacturer = None
            cluster = _name(item.get("cluster"))
            path = [site]
            place = [site, cluster]
            detail = role or "Virtual machine"
        specs = _specs(item, object_type)
        return InventoryRecord(
            object_type=object_type,
            external_id=str(item["id"]),
            name=str(item.get("name") or item.get("display") or f"#{item['id']}"),
            detail=detail,
            model=model,
            manufacturer=manufacturer,
            serial=item.get("serial") or None,
            asset_tag=item.get("asset_tag") or None,
            status=str(status_value) if status_value else None,
            active=status_value not in INACTIVE,
            location=" / ".join(part for part in place if part) or None,
            address=_name(primary, "address"),
            url=f"{self.web_base}{web}{item['id']}/",
            platform=_name(item.get("platform")),
            location_path=[part for part in path if part],
            description=item.get("description") or None,
            specs=specs,
        )

    async def search(
        self, object_type: str, text: str | None, limit: int
    ) -> list[InventoryRecord]:
        api, _ = self._paths(object_type)
        params: dict[str, Any] = {"limit": limit, "ordering": "name"}
        if text and text.strip():
            params["q"] = text.strip()
        data = await self._request(api, **params)
        results = data.get("results") if isinstance(data, dict) else None
        return [self._record(object_type, item) for item in (results or [])[:limit]]

    async def get(self, object_type: str, external_id: str) -> InventoryRecord:
        api, _ = self._paths(object_type)
        if not external_id.isdigit():
            raise DomainError(status_code=404, detail=f"Not found in {LABEL}")
        return self._record(object_type, await self._request(f"{api}{external_id}/"))

    async def locations(self) -> list[InventoryLocation]:
        """Sites, nested locations and racks, each with its full path and
        device count."""
        sites = await self._all("/api/dcim/sites/")
        locations = await self._all("/api/dcim/locations/")
        racks = await self._all("/api/dcim/racks/")
        site_names = {item["id"]: str(item.get("name")) for item in sites}
        by_id = {item["id"]: item for item in locations}

        def location_path(location_id: int | None, depth: int = 0) -> list[str]:
            item = by_id.get(location_id) if location_id is not None else None
            if item is None or depth > 20:
                return []
            parent = _id(item.get("parent"))
            above = (
                location_path(parent, depth + 1)
                if parent is not None
                else [site_names.get(_id(item.get("site")), "") or ""]
            )
            return [*above, str(item.get("name"))]

        def count(item: dict[str, Any]) -> int | None:
            value = item.get("device_count")
            return value if isinstance(value, int) else None

        result = [
            InventoryLocation(
                path=[str(item.get("name"))], kind="site", devices=count(item)
            )
            for item in sites
        ]
        for item in locations:
            result.append(
                InventoryLocation(
                    path=location_path(item["id"]), kind="location", devices=count(item)
                )
            )
        for item in racks:
            above = location_path(_id(item.get("location"))) or [
                site_names.get(_id(item.get("site")), "") or ""
            ]
            result.append(
                InventoryLocation(
                    path=[*above, str(item.get("name"))],
                    kind="rack",
                    devices=count(item),
                )
            )
        return [item for item in result if item.path and all(item.path)]

    async def manufacturers(self) -> list[InventoryManufacturer]:
        """Manufacturers with their use: devices, installed components
        (modules, inventory items) and catalog types."""
        items = await self._all("/api/dcim/manufacturers/")
        devices = collections.Counter(
            _name((item.get("device_type") or {}).get("manufacturer"))
            for item in await self._all("/api/dcim/devices/")
            if isinstance(item.get("device_type"), dict)
        )
        components = collections.Counter(
            _name((item.get("module_type") or {}).get("manufacturer"))
            for item in await self._all("/api/dcim/modules/")
            if isinstance(item.get("module_type"), dict)
        )
        components.update(
            _name(item.get("manufacturer"))
            for item in await self._all("/api/dcim/inventory-items/")
        )

        def number(item: dict[str, Any], key: str) -> int:
            value = item.get(key)
            return value if isinstance(value, int) else 0

        return sorted(
            (
                InventoryManufacturer(
                    name=str(item["name"]),
                    devices=devices.get(str(item["name"]), 0),
                    components=components.get(str(item["name"]), 0),
                    types=number(item, "devicetype_count")
                    + number(item, "moduletype_count"),
                    platforms=number(item, "platform_count"),
                )
                for item in items
                if item.get("name")
            ),
            key=lambda item: item.name.lower(),
        )


def _conforms(netbox: NetBox) -> tuple[InventorySource, InventoryCatalog]:
    """mypy checks here that the client fulfils its contracts."""
    return netbox, netbox


def client_for(config: NetBoxConfig) -> NetBox | None:
    if not config.url or not config.token:
        return None
    return NetBox(
        config.url,
        config.web_base,
        config.token.get_secret_value(),
        config.timeout_seconds,
    )


async def client(session: AsyncSession | None = None) -> NetBox | None:
    """The configured client, or None when NetBox is not set up."""
    return client_for(await netbox_config(session))

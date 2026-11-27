"""Capabilities an integration can offer, as structural types.

A client implements a contract by having its methods; mypy checks it where
the integration declares it (`_conforms` in the integration's client
module). Contracts stay small: one per capability, not one per system.
Planned contracts (spool inventory, costs) are listed in `.local/plans/integrations.md` and added with their first adapter.
"""

from datetime import date, datetime
from typing import Any, Protocol

from pydantic import BaseModel, computed_field

from app.integrations.base import Binary


class Notifier(Protocol):
    """Pushes a message to a named target (e.g. a phone)."""

    async def notify(
        self, target: str, title: str, message: str, url: str | None = None
    ) -> None: ...

    async def notify_services(self) -> list[str]:
        """Targets that can be chosen in the settings."""
        ...


class EntityStates(Protocol):
    """Reads and switches entities by id (smart plugs: energy, power,
    on/off)."""

    async def state(self, entity: str) -> dict[str, Any]: ...

    async def states(self) -> list[dict[str, Any]]: ...

    async def history(
        self, entity: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]: ...

    async def call_service(self, domain: str, service: str, entity: str) -> None: ...


class DocumentRecord(BaseModel):
    """A document in an external document store."""

    id: int
    title: str
    created: date | None = None
    filename: str | None = None
    #: Link to the document in the store's web interface.
    url: str


class DocumentStore(Protocol):
    """Finds documents that stay in the external store (no copy)."""

    async def search(self, text: str | None, limit: int) -> list[DocumentRecord]:
        """Full-text search; without text the newest documents."""
        ...

    async def document(self, document_id: int) -> DocumentRecord:
        """One document; DomainError(404) when it is gone."""
        ...

    async def thumbnail(self, document_id: int) -> Binary: ...

    async def download(self, document_id: int, max_bytes: int) -> Binary: ...


class InventoryRecord(BaseModel):
    """A device or virtual machine in an external inventory, normalized."""

    object_type: str
    external_id: str
    name: str
    #: Role, kind or cluster.
    detail: str | None = None
    model: str | None = None
    manufacturer: str | None = None
    serial: str | None = None
    asset_tag: str | None = None
    status: str | None = None
    active: bool = True
    #: Site, rack or cluster as one text.
    location: str | None = None
    #: Primary IP address.
    address: str | None = None
    url: str | None = None
    #: Operating system or platform, e.g. "Proxmox LXC".
    platform: str | None = None
    #: Site, location and rack names, outermost first (to find the local
    #: location); a location may sit deeper in the local tree.
    location_path: list[str] = []
    #: Services: the device or VM they run on, protocol and ports.
    parent_object_type: str | None = None
    parent_external_id: str | None = None
    protocol: str | None = None
    ports: list[int] = []
    description: str | None = None
    #: Host name of the machine (agents).
    hostname: str | None = None
    #: Agent or firmware version.
    version: str | None = None
    #: Last contact of an agent.
    last_seen_at: datetime | None = None
    #: Technical data under well-known keys, filled into the asset type's
    #: custom fields of the same key: `cpu`, `cpu_cores`, `vcpu`, `ram_gb`,
    #: `disk_gb`, `os`.
    specs: dict[str, str | int | float] = {}


class InventorySource(Protocol):
    """Devices and virtual machines of an external inventory (read-only)."""

    #: Object types it offers, e.g. {"device": "Device"}.
    object_types: dict[str, str]

    async def search(
        self, object_type: str, text: str | None, limit: int
    ) -> list[InventoryRecord]: ...

    async def get(self, object_type: str, external_id: str) -> InventoryRecord:
        """One object; DomainError(404) when it is gone."""
        ...


class InventoryLocation(BaseModel):
    """A site, location or rack with its path, outermost first."""

    path: list[str]
    #: site | location | rack
    kind: str
    #: Devices there, including nested locations (None if unknown).
    devices: int | None = None


class InventoryManufacturer(BaseModel):
    """A manufacturer and how it is used in the inventory."""

    name: str
    #: Devices of its device types.
    devices: int = 0
    #: Installed components: modules and inventory items (disks, CPUs, …).
    components: int = 0
    #: Device and module types (catalog entries, used or not).
    types: int = 0
    platforms: int = 0


class InventoryCatalog(Protocol):
    """Master data of an external inventory (sites, racks, manufacturers)."""

    async def locations(self) -> list[InventoryLocation]: ...

    async def manufacturers(self) -> list[InventoryManufacturer]: ...


class InventoryColumn(BaseModel):
    key: str
    label: str


class InventoryRows(BaseModel):
    """One inventory list of a host (packages, ports, …) as a table."""

    columns: list[InventoryColumn]
    rows: list[dict[str, str | int | float | bool | None]]
    #: All matching rows; `rows` holds at most the requested limit.
    total: int


class VulnerabilitySummary(BaseModel):
    """Open vulnerabilities by severity."""

    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    #: Without severity (not rated yet).
    other: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> int:
        return self.critical + self.high + self.medium + self.low + self.other


class Vulnerability(BaseModel):
    id: str
    severity: str | None = None
    score: float | None = None
    package: str | None = None
    version: str | None = None
    #: e.g. "Package less than 3.13.5-2+deb13u5".
    condition: str | None = None
    description: str | None = None
    url: str | None = None
    published_at: datetime | None = None
    detected_at: datetime | None = None


class Vulnerabilities(BaseModel):
    summary: VulnerabilitySummary
    items: list[Vulnerability]
    #: Matching items; `items` holds at most the requested limit.
    total: int


class HostInventory(Protocol):
    """What is installed and running on a host, and its vulnerabilities
    (Wazuh; later the own inventory agent)."""

    #: List key → label, e.g. {"packages": "Packages"}.
    inventory_lists: dict[str, str]

    async def inventory_list(
        self,
        object_type: str,
        external_id: str,
        kind: str,
        text: str | None,
        limit: int,
    ) -> InventoryRows: ...

    async def vulnerabilities(
        self,
        object_type: str,
        external_id: str,
        severity: str | None,
        text: str | None,
        limit: int,
    ) -> Vulnerabilities: ...

    async def vulnerability_summaries(
        self, object_type: str, external_ids: list[str]
    ) -> dict[str, VulnerabilitySummary]:
        """Summaries for many hosts at once (asset list)."""
        ...


class FirmwareFile(BaseModel):
    name: str
    size: int | None = None
    #: From the registry, to check the download and to tell imported files.
    sha256: str | None = None


class FirmwareRelease(BaseModel):
    """One version of a firmware package (e.g. built by CI)."""

    version: str
    created_at: datetime | None = None
    #: Page of the version in the registry's web interface.
    url: str | None = None
    files: list[FirmwareFile] = []


class FirmwareSource(Protocol):
    """Firmware images published to a package registry (Forgejo)."""

    #: Package name, e.g. "station-firmware".
    package: str

    async def releases(self, limit: int) -> list[FirmwareRelease]:
        """Newest first."""
        ...

    async def download(self, version: str, name: str, max_bytes: int) -> Binary: ...

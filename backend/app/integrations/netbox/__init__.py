"""NetBox: devices and virtual machines linked to assets (read-only)."""

from app.integrations.base import Integration, register
from app.integrations.contracts import InventoryCatalog, InventorySource
from app.integrations.netbox.api import LABEL, NetBox, client, client_for
from app.integrations.netbox.settings import NETBOX, netbox_config

INTEGRATION = register(
    Integration(
        key="netbox",
        label=LABEL,
        section=NETBOX,
        capabilities=(InventorySource, InventoryCatalog),
        client=client,
        description="Devices, virtual machines and services linked to assets "
        "and services; sites, racks and manufacturers as master data.",
    )
)

__all__ = ["NetBox", "client", "client_for", "netbox_config"]

"""Wazuh: agents linked to assets, their inventory and vulnerabilities
(read-only)."""

from app.integrations.base import Integration, register
from app.integrations.contracts import HostInventory, InventorySource
from app.integrations.wazuh.api import LABEL, Wazuh, client, client_for
from app.integrations.wazuh.settings import WAZUH, wazuh_config

INTEGRATION = register(
    Integration(
        key="wazuh",
        label=LABEL,
        section=WAZUH,
        capabilities=(InventorySource, HostInventory),
        client=client,
        description="Agents linked to assets or created as assets, with "
        "operating system, serial number and hardware; installed software, "
        "open ports and vulnerabilities on the asset.",
    )
)

__all__ = ["Wazuh", "client", "client_for", "wazuh_config"]

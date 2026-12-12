from app.integrations.base import integrations, with_capability
from app.integrations.contracts import (
    DocumentStore,
    EntityStates,
    InventoryCatalog,
    InventorySource,
    Notifier,
)


def test_home_assistant_is_registered_with_its_capabilities():
    found = {item.key: item for item in integrations()}
    ha = found["homeassistant"]
    assert ha.label == "Home Assistant"
    assert set(ha.capabilities) == {EntityStates, Notifier}
    # The settings section keeps its key, so stored values stay valid.
    assert ha.section.key == "homeassistant"
    assert ha in with_capability(Notifier)
    assert [item.key for item in with_capability(EntityStates)] == ["homeassistant"]


def test_document_and_inventory_providers():
    assert [item.key for item in with_capability(DocumentStore)] == ["paperless"]
    assert [item.key for item in with_capability(InventorySource)] == [
        "netbox",
        "wazuh",
    ]
    assert [item.key for item in with_capability(InventoryCatalog)] == ["netbox"]
    keys = {item.key: item.section.key for item in integrations()}
    assert keys == {"forgejo": "forgejo", "github": "github",
                    "homeassistant": "homeassistant",
                    "netbox": "netbox", "paperless": "paperless",
                    "wazuh": "wazuh"}  # fmt: skip

# Asset Model

[Documentation](../README.md) · [System overview](system-overview.md) · [Assets](../guide/assets.md)

The asset module keeps devices, software, consumables, contracts and services
with their relations. Master data (types, models, companies, people, locations)
is shared; external systems are linked by references, never copied as owners.

```mermaid
erDiagram
    ASSET_TYPE ||--o{ ASSET_MODEL : "has"
    ASSET_TYPE ||--o{ ASSET : "classifies"
    ASSET_MODEL |o--o{ ASSET : "model of"
    ASSET |o--o{ ASSET : "installed in"
    LOCATION |o--o{ LOCATION : "inside"
    LOCATION |o--o{ ASSET : "located at"
    PERSON |o--o{ ASSET : "assigned to"
    COMPANY |o--o{ ASSET : "manufacturer, supplier"
    COMPANY |o--o{ PERSON : "employs"
    ASSET ||--o{ ASSET_EVENT : "history"
    ASSET ||--o{ ASSET_DOCUMENT_LINK : "documents"
    SOFTWARE_PRODUCT |o--o{ SOFTWARE_LICENSE : "licensed as"
    SOFTWARE_LICENSE ||--o{ LICENSE_ASSIGNMENT : "assigned"
    LICENSE_ASSIGNMENT }o--o| ASSET : "to asset"
    LICENSE_ASSIGNMENT }o--o| PERSON : "to person"
    CONSUMABLE_ITEM ||--o{ CONSUMABLE_STOCK : "stocked"
    CONSUMABLE_STOCK }o--|| LOCATION : "at"
    CONTRACT ||--o{ CONTRACT_ITEM : "covers"
    CONTRACT_ITEM }o--o| ASSET : "asset"
    CONTRACT_ITEM }o--o| SOFTWARE_LICENSE : "license"
    CONTRACT_ITEM }o--o| SERVICE : "service"
    SERVICE ||--o{ CI_RELATION : "source or target"
    ASSET ||--o{ CI_RELATION : "source or target"
    ASSET ||--o{ ASSET_EXTERNAL_REF : "linked to"
    SERVICE ||--o{ ASSET_EXTERNAL_REF : "linked to"
```

## Overview

- **Type, model, asset:** a type defines custom fields; a model's defaults fill
  empty fields of its assets. An asset can sit inside another one (loops are
  rejected).
- **Master data** (locations as a tree, people, companies) is referenced with
  `SET NULL` or `RESTRICT`, so deleting it never silently deletes assets.
- **History:** lifecycle changes and edits are written as asset events.
- **Services and dependencies:** `ci_relation` connects assets and services in
  both directions; the graph views draw them.
- **External references** link an asset or service to NetBox, Wazuh and other
  inventory sources; documents can live in Paperless-ngx.

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Models | [`assets/models.py`](../../backend/app/modules/assets/models.py) | All tables above (prefix `asset_` for master data) |
| Inventory links | `assets/inventory_links.py` | Any `InventorySource` (NetBox, Wazuh) |
| Host inventory | `assets/host_inventory.py` | Software lists and vulnerabilities (Wazuh) |
| Attachments | `assets/attachments.py` | Documents in Paperless-ngx |
| Integrations | `app/integrations/` (`netbox`, `wazuh`, `paperless`) | Clients behind the contracts in `contracts.py` |

The diagram leaves out images, import profiles and runs, consumable movements
and custom field sets; see the models file for every column.

## Related Documents

- [Assets](../guide/assets.md): pages, lifecycle, licenses, consumables, contracts, services, integrations
- [Printers, stations and agents as assets](../guide/assets.md#printers-stations-and-agents)

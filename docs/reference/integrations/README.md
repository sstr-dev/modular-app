# Integrations

[Documentation](../../README.md) · [Settings](../settings.md) · [System overview](../../architecture/system-overview.md)

External systems are optional. Each one is configured under **App settings**
(or its environment variables), has a **Test** button and never blocks request
handling: calls have timeouts and report clear errors.

```mermaid
flowchart LR
    app["Modular App<br/>API process"]
    ha["Home Assistant<br/>smart plugs, notify"]
    inventory["FilaMan / Spoolman<br/>spool inventory"]
    paperless["Paperless-ngx<br/>asset documents"]
    netbox["NetBox<br/>devices and VMs"]
    wazuh["Wazuh<br/>agents, software, vulnerabilities"]
    forgejo["Forgejo<br/>station firmware, plugin catalogs"]
    github["GitHub<br/>plugin catalogs"]
    mail["SMTP, Pushover<br/>notifications"]
    oidc["OIDC provider<br/>login"]

    app --> ha
    app --> inventory
    app --> paperless
    app --> netbox
    app --> wazuh
    app --> forgejo
    app --> github
    app --> mail
    app --> oidc
```

| System | Used for | Documented in |
| --- | --- | --- |
| Home Assistant | Smart-plug energy and switching, notify services | [Costs, energy and smart plugs](../../guide/costs-energy.md#smart-plugs-home-assistant), [Notifications](../../guide/notifications.md) |
| FilaMan, Spoolman | Spool inventory, usage booking, weighing, tag UIDs | [Spool inventory](../../guide/filaments.md#spool-inventory-spoolman-or-filaman) |
| Paperless-ngx | Asset documents | [Paperless-ngx](paperless.md) |
| NetBox | Asset master data and links | [NetBox](netbox.md) |
| Wazuh | Agents as inventory source, software lists, vulnerabilities | [Wazuh](wazuh.md) |
| Forgejo | Station firmware versions, plugin catalogs | [Devices](../../guide/devices.md#firmware-from-the-package-registry), [Plugin catalog](../../development/plugins.md#plugin-catalog) |
| GitHub | Plugin catalogs (index file, release assets) | [Plugin catalog](../../development/plugins.md#plugin-catalog) |
| SMTP, Pushover | Notifications, account emails | [Notifications](../../guide/notifications.md) |
| OIDC provider | Single sign-on | [Authentication and SSO](../../guide/authentication.md) |

Code: one package per system in `backend/app/integrations/` (settings section,
client, registry entry), capabilities as protocols in `contracts.py`; the spool
inventories live in `backend/app/modules/printers/inventory/`.

# Documentation

Handbook for Modular App, a modular, self-hosted platform for tools, integrations,
and event-driven automation. Printer management is its first major use case.
See the [project overview](../README.md) for a short introduction and
[Features and roadmap](features.md) for detailed features, planned
work, and integration ideas. Menu names match the English interface.

## Folders

| Folder | For | Question it answers |
| --- | --- | --- |
| [`guide/`](guide) | Users and administrators | How do I do this in the UI? |
| [`architecture/`](architecture) | Everyone | How do the parts fit together? |
| [`operations/`](operations) | Operators | How do I install, run and update it? |
| [`runbooks/`](runbooks) | Operators | What do I do now, step by step? |
| [`reference/`](reference) | Operators and developers | Which setting, event or value is it? |
| [`development/`](development) | Developers | How do I extend it? |

## Architecture Map

```mermaid
flowchart LR
    users["Users and admins"]
    server["Server<br/>API, worker, Beat"]
    data["Data<br/>database, Redis, blobs"]
    farm["Print farm<br/>printers, agents, stations"]
    platform["Platform<br/>apps, assets, jobs, plugins"]
    integrations["External systems"]
    ops["Operations"]

    users --> server
    server --> data
    server --> farm
    server --> platform
    server --> integrations
    ops -. runs .-> server
    ops -. backs up .-> data
```

### Document Mapping

```mermaid
flowchart LR
    server["Server"]
    farm["Print farm"]
    platform["Platform"]
    data["Data"]
    integrations["External systems"]
    ops["Operations"]

    serverDocs["architecture/system-overview,<br/>settings-pattern, events-and-notifications,<br/>authentication-flow<br/>reference/events"]
    farmDocs["architecture/printer-agent-pattern,<br/>device-station-pattern, print-lifecycle,<br/>spool-inventory-and-nfc, production-dispatch<br/>guide/printers, filaments, print-files,<br/>production, maintenance, cameras, costs-energy,<br/>notifications, agents, devices<br/>development/agent-modules-and-protocol"]
    platformDocs["architecture/asset-model<br/>guide/user-guide, assets, authentication,<br/>jobs, administration, apps-repository-files<br/>reference/assets-import-export<br/>development/plugins"]
    dataDocs["reference/settings (storage, database)<br/>runbooks/backup-and-restore,<br/>sqlite-to-postgresql, storage-local-to-s3"]
    integrationsDocs["reference/integrations/*<br/>guide/costs-energy (Home Assistant)<br/>guide/filaments (FilaMan, Spoolman)"]
    opsDocs["operations/operations, containers-and-ci<br/>runbooks/*<br/>reference/processes-ports-and-redis"]

    server --> serverDocs
    farm --> farmDocs
    platform --> platformDocs
    data --> dataDocs
    integrations --> integrationsDocs
    ops --> opsDocs
```

Start with the [System overview](architecture/system-overview.md) for the
components and how they communicate.

## Print farm

| Page | Contents |
| --- | --- |
| [Printers](guide/printers.md) | Connecting printers (Moonraker, OctoPrint, PrusaLink), live overview, recorded prints, operating, multi-tool, fleet overview, backup |
| [Filaments, spools and NFC](guide/filaments.md) | Filament library and profiles, Spoolman/FilaMan, usage booking, weighing, low stock, NFC tags and readers |
| [Print files](guide/print-files.md) | G-code library, sending to printers, file storage (local/S3) |
| [Production](guide/production.md) | Projects, parts, automatic dispatch, operator confirmation, schedule |
| [Maintenance](guide/maintenance.md) | Recurring maintenance of printers and assets: intervals, reminders, holding printers |
| [Costs, energy and smart plugs](guide/costs-energy.md) | Print costs, Home Assistant plugs, automatic switch-off |
| [Cameras](guide/cameras.md) | Live view, snapshots and timelapses per print |
| [Notifications](guide/notifications.md) | Email, Pushover and Home Assistant messages for farm events |
| [Agents](guide/agents.md) | The LAN agent: setup, administration, settings, printer instances, commands |
| [Devices](guide/devices.md) | ESP32 spool stations: pairing, tokens, NFC, local page, firmware updates |

## Platform

| Page | Contents |
| --- | --- |
| [User guide](guide/user-guide.md) | Getting started, pages and permissions, apps, notes |
| [Administration](guide/administration.md) | Plugins, datastore, jobs, schedules and workers |
| [Assets](guide/assets.md) | Devices and infrastructure: asset types with custom fields, lifecycle and history, locations, people, companies, licenses, consumables, contracts, services |
| [Asset import, export and API](reference/assets-import-export.md) | File formats (CSV, YAML) and the asset API |
| [Authentication and SSO](guide/authentication.md) | Login options, OIDC providers, group mappings |
| [Jobs and schedules](guide/jobs.md) | Webhooks, event rules, recurring cleanup |
| [Plugins and modules](development/plugins.md) | Using and writing plugins, adding a domain module |
| [GitHub repository files](guide/apps-repository-files.md) | Installing browser apps from single repository files |

## Operation

| Page | Contents |
| --- | --- |
| [Installation and operations](operations/operations.md) | Requirements, setup, processes, updates, troubleshooting |
| [Containers and CI](operations/containers-and-ci.md) | Images, Compose, CI and registry |
| [Runbooks](runbooks/README.md) | Backup and restore, update, database and storage moves, agent and station recovery, admin access, outages |
| [Processes, ports and Redis](reference/processes-ports-and-redis.md) | Processes, connections for firewalls and proxies, Redis URLs and keys |
| [Integrations](reference/integrations/README.md) | Home Assistant, FilaMan/Spoolman, Paperless-ngx, NetBox, Wazuh, Forgejo, SMTP, OIDC |
| [Settings reference](reference/settings.md) | Environment variables, App settings page, defaults and effects |
| [Events and lifecycle](reference/events.md) | Domain events, local event bus, startup and shutdown |

## Architecture

| Page | Contents |
| --- | --- |
| [System overview](architecture/system-overview.md) | Components, communication paths and authentication, from printer to browser |
| [Printer agent pattern](architecture/printer-agent-pattern.md) | Enrollment, WebSocket session, configuration, command flow |
| [Device station pattern](architecture/device-station-pattern.md) | Pairing, device token, signed server requests, firmware updates |
| [Print lifecycle](architecture/print-lifecycle.md) | Print states and what happens when a print ends |
| [Spool inventory and NFC](architecture/spool-inventory-and-nfc.md) | Which inventory leads, NFC scan flow |
| [Production dispatch](architecture/production-dispatch.md) | Plate states and the dispatch decision |
| [Events and notifications](architecture/events-and-notifications.md) | Event bus, notifications, event rules, webhooks |
| [Settings pattern](architecture/settings-pattern.md) | Environment, stored values and defaults; secrets |
| [Authentication flow](architecture/authentication-flow.md) | Password and OIDC login, credentials of users, scripts, agents and devices |
| [Asset model](architecture/asset-model.md) | Entities and relations of the asset module |

## Development

| Topic | Entry point |
| --- | --- |
| Backend scripts, structure, migrations, workers | [Backend reference](../backend/README.md), [workers](../backend/app/workers/README.md) |
| Domain modules and the module template | [Domain modules](../backend/app/modules/README.md), [blueprint](../backend/app/modules/_blueprint/README.md) |
| Frontend development, generated client, Playwright | [Frontend reference](../frontend/README.md) |
| Agent modules and protocol | [Agents → module development](development/agent-modules-and-protocol.md#module-development) |
| Job handlers and Celery tasks | [Jobs → new handlers](guide/jobs.md#new-handlers-and-worker-tasks) |
| Spool station firmware: build, flash, wiring | [Spool station firmware](../firmware/station/README.md) |

## Keeping the docs current

Document changes to UI workflows, settings or interfaces in the page that owns
the topic and link new pages here. Settings defaults live in
[settings.md](reference/settings.md); module READMEs do not repeat startup or settings
guides.

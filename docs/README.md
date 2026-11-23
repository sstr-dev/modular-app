# Documentation

Handbook for Modular App, a modular, self-hosted platform for tools, integrations,
and event-driven automation. Printer management is its first major use case.
See the [project overview](../README.md) for a short introduction and
[Features and roadmap](features.md) for detailed features, planned
work, and integration ideas. Menu names match the English interface.

## Print farm

| Page | Contents |
| --- | --- |
| [Printers](printers.md) | Connecting printers (Moonraker, OctoPrint, PrusaLink), live overview, recorded prints, operating, multi-tool, fleet overview, backup |
| [Filaments, spools and NFC](filaments.md) | Filament library and profiles, Spoolman/FilaMan, usage booking, weighing, low stock, NFC tags and readers |
| [Print files](print-files.md) | G-code library, sending to printers, file storage (local/S3) |
| [Production](production.md) | Projects, parts, automatic dispatch, operator confirmation, schedule |
| [Costs, energy and smart plugs](costs-energy.md) | Print costs, Home Assistant plugs, automatic switch-off |
| [Cameras](cameras.md) | Live view, snapshots and timelapses per print |
| [Notifications](notifications.md) | Email, Pushover and Home Assistant messages for farm events |
| [Agents](agents.md) | The LAN agent: setup, printer instances, commands, protocol |
| [Devices](devices.md) | ESP32 spool stations: pairing, tokens, NFC, local page, firmware updates |

## Platform

| Page | Contents |
| --- | --- |
| [User guide](user-guide.md) | Pages and permissions, apps, notes, plugins, jobs and workers |
| [Assets](assets.md) | Devices and infrastructure: asset types with custom fields, lifecycle and history, locations, people, companies |
| [Authentication and SSO](authentication.md) | Login options, OIDC providers, group mappings |
| [Jobs and schedules](jobs.md) | Webhooks, event rules, recurring cleanup |
| [Plugins and modules](plugins.md) | Using and writing plugins, adding a domain module |
| [GitHub repository files](apps-repository-files.md) | Installing browser apps from single repository files |

## Operation

| Page | Contents |
| --- | --- |
| [Installation and operations](operations.md) | Requirements, setup, processes, updates, troubleshooting, containers, CI and registry |
| [Settings reference](settings.md) | Environment variables, App settings page, defaults and effects |
| [Events and lifecycle](events.md) | Domain events, local event bus, startup and shutdown |

## Development

| Topic | Entry point |
| --- | --- |
| Backend scripts, structure, migrations, workers | [Backend reference](../backend/README.md), [workers](../backend/app/workers/README.md) |
| Domain modules and the module template | [Domain modules](../backend/app/modules/README.md), [blueprint](../backend/app/modules/_blueprint/README.md) |
| Frontend development, generated client, Playwright | [Frontend reference](../frontend/README.md) |
| Agent modules and protocol | [Agents → module development](agents.md#module-development) |
| Job handlers and Celery tasks | [Jobs → new handlers](jobs.md#new-handlers-and-worker-tasks) |
| Spool station firmware: build, flash, wiring | [Spool station firmware](../firmware/station/README.md) |

## Keeping the docs current

Document changes to UI workflows, settings or interfaces in the page that owns
the topic and link new pages here. Settings defaults live in
[settings.md](settings.md); module READMEs do not repeat startup or settings
guides.

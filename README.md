# Modular App

A modular, self-hosted platform that brings tools, integrations, and event-driven
automation together.

Built around practical needs and designed to be useful to others, Modular App
connects services and everyday workflows for home labs, connected homes, and
personal infrastructure. Modules and plugins let it grow with your needs;
printer management and asset management are its major use cases.

## Highlights

- **Extensible platform:** modules, configurable plugins, browser apps, and notes.
- **Events and automation:** event rules, webhooks, background jobs, schedules,
  and notifications.
- **Print workflows:** live monitoring, print control, files, cameras, filament
  inventory, and NFC support.
- **Projects and production:** parts, target quantities, automatic dispatch,
  operator confirmation, and progress tracking.
- **Costs and measurements:** per-print material, energy, and machine costs;
  live power and measured energy through Home Assistant smart plugs, with
  automatic switch-off.
- **Assets and CMDB:** devices and infrastructure with lifecycle and history,
  licenses, consumables, contracts, services and their dependencies as a graph.
- **Integrations:** NetBox devices and VMs, Wazuh agents with installed software
  and vulnerabilities, and Paperless-ngx documents linked to assets.
- **Devices:** ESP32 spool stations with pairing, NFC, and over-the-air firmware
  updates from the CI package registry.
- **Shared administration:** users, roles, permissions, OIDC single sign-on,
  API keys, and audit logs.
- **Self-hosting:** Docker images, SQLite or PostgreSQL, and local or S3-compatible
  file storage.

## What's next

An MCP server is on the backlog, as is writing changes back to NetBox. Integration
ideas include broader Home Assistant integration.
See [Features and roadmap](docs/features.md) for feature details,
planned work, and ideas.

## Get started

- [Installation and operations](docs/operations/operations.md) — setup, Docker, and updates.
- [Documentation](docs/README.md) — user, operator, and developer guides.
- [Security policy](SECURITY.md) — how to report vulnerabilities privately.

Built with FastAPI and React. License: [MIT](LICENSE).

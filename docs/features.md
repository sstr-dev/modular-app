# Features and roadmap

[Documentation](README.md) · [Project overview](../README.md)

Explore available features, planned work, and integration ideas. The linked
guides document setup, requirements, and device-specific limitations.

## Available features

### Modular platform and plugins

Extend the application with domain modules and configurable backend plugins.

- Install plugins from a local directory or ZIP package, configure them, and
  manage their lifecycle from the administration interface.
- Subscribe plugins to application events and connect them to event rules.
- Store plugin data in namespaced JSON storage and add domain modules using the
  shared module blueprint.
- Bring browser apps and notes into the same interface.

See [Plugins and modules](plugins.md) and the [User guide](user-guide.md).

### Events, jobs, and notifications

Connect application activity to background work and external services.

- Create jobs from matching event rules or run them on interval schedules.
- Send outbound webhooks and track persistent jobs, attempts, status, and results.
- Run background work through Celery workers with separate scheduling processes.
- Receive notifications through email, Pushover, or Home Assistant.

See [Jobs and schedules](jobs.md), [Events](events.md), and
[Notifications](notifications.md).

### Printer management and production

Manage printing workflows through agents running in the printers' LAN.

- Connect Moonraker/Klipper, OctoPrint, and PrusaLink printers, including supported
  Creality CFS and multi-tool configurations such as Prusa INDX/XL.
- Monitor live printer status, use a fleet display, control prints, and review
  recorded print history.
- Organize print files and production projects with parts, target quantities,
  priorities, and progress tracking.
- Dispatch work automatically to suitable printers, confirm produced quantities,
  and track plates in progress and the production schedule.
- View cameras and capture snapshots and timelapses, including MP4 when ffmpeg
  is installed (available in the Docker image variant with ffmpeg).

See [Printers](printers.md), [Print files](print-files.md),
[Production](production.md), and [Cameras](cameras.md).

### Filament, costs, and energy

Keep materials and resource usage connected to printing workflows.

- Manage a filament library and profiles, with Spoolman or FilaMan for spool
  inventory, automatic usage booking, and low-stock warnings.
- Work with OpenPrintTag, OpenSpool, and FilaMan NFC tags using supported readers;
  connect optional ESP32 spool stations. Capabilities depend on reader and tag type.
- Calculate per-print material, energy, and machine-time costs, preserving a
  cost snapshot in print history.
- Measure energy per print and display live power through Home Assistant smart
  plugs; use estimated consumption when measured energy is unavailable.
- View power and energy charts, control smart plugs, and configure automatic
  switch-off after completed prints.

See [Filaments, spools and NFC](filaments.md), [Devices](devices.md), and
[Costs and energy](costs-energy.md).

### Access and administration

Manage access and configuration across modules from one application.

- Users, roles, permissions, API keys, and single sign-on through OIDC.
- Audit logs for recorded actions and centrally managed module settings.
- Administration pages for plugins, jobs, schedules, workers, and agents.

See [Authentication and SSO](authentication.md),
[Settings](settings.md), and the [User guide](user-guide.md).

### Self-hosting

Run the platform on your own infrastructure with independently operated services.

- Container images for the application and LAN agent; separate API, worker,
  scheduler, and migration roles.
- SQLite or PostgreSQL, Redis/Valkey, and local or S3-compatible file storage.
- Docker Compose deployment and documented setup, updates, and operations.
- MIT-licensed source code.

See [Installation and operations](operations.md).

## Planned

These are backlog items, not available features or delivery commitments.

- **MCP server:** expose selected existing application capabilities to AI tools,
  with permission checks and an audit trail.
- **Model library:** manage STL/3MF files and link them to print files, followed
  by collections, revisions, and previews in later stages.
- **Connected weighing:** identify a spool by NFC, use its station measurement
  to propose a remaining-weight correction, and update inventory after confirmation.
- **Personal notifications:** let each user select notification channels and events.
- **Agent camera access:** relay camera images through the LAN agent when the
  backend cannot reach the printer network directly.
- **NFC workflow improvements:** simplify reassigning tags to new spools and open
  spool or profile pages through smartphone scans.

## Ideas

Possible directions, with scope and priority still open:

- NetBox synchronization and management.
- Broader Home Assistant integration.
- Filament profile exchange with PrusaSlicer and OrcaSlicer.
- QR labels and spool-label OCR.
- Additional interface languages.
- ESPHome-based spool stations and RTSP cameras.
- Folder/NAS model imports and semantic search.

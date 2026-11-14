# Printers

[Documentation](README.md) · [Agents](agents.md) · [User guide](user-guide.md)

## Manage and connect printers

Under **Admin → Printer management**, superusers create and edit printers with a
name, model, group, notes and connection settings. Live providers:

| Provider | Connection | Live data | Actions |
| --- | --- | --- | --- |
| `moonraker` (Klipper) | WebSocket subscriptions, HTTP fallback; variants `default`, `creality`, `creality_nexusp` | Push | history (import to recorded prints), pause/resume/cancel, send files, home, temperatures, speed |
| `octoprint` | REST polling (`X-Api-Key`) | Every 5 s | pause/resume/cancel, send files, home, temperatures, speed (50–200 %) |
| `prusalink` | REST polling, API v1 (`X-Api-Key`, or digest login with `username`/`password` in advanced JSON); `storage` `usb` (default) or `local` | Every 5 s | pause/resume/cancel, send files |

All drivers report the same provider-independent state, so the overview, recorded
prints, events and production work identically. OctoPrint has no lasting
"finished" state: after a print, the last job's completion (100 % or less)
is reported as completed or cancelled. Other providers can be stored in inventory
without a live adapter.

Enter the Moonraker URL and optional API key. Editing preserves stored connection
settings; an empty API-key field keeps the existing key. **Remove API key** clears
it. **Replace connection settings** requires the complete configuration; an empty
key then removes authentication. Credentials are excluded from read responses.

Assign printers under **Admin → Agents → Details → Assigned printers**. Allowed
actions are selected per printer there; only actions the connected agent
advertises can be enabled (unknown actions would make the agent reject its whole
configuration, so the backend refuses them). The backend
supplies their connection settings to the agent. Printer edits update assigned
agent configurations; deleting a printer removes its instances. Detected names,
models and firmware remain separate from manually entered inventory fields.

See [Moonraker instances](agents.md#moonraker-printer-instances) for agent setup and
[WebSocket subscriptions and logging](agents.md#websocket-subscriptions-and-logging)
for connection settings, captured events and logging.

### CSV import

**Printer management → Import CSV** creates many printers at once. The file
needs a header row and `name`; optional columns are `provider` (default
`moonraker`; alias `type`), `url` (aliases `ip`, `host`; `http://` is added when
missing), `api_key`, `username`, `password`, `storage`, `provider_variant`,
`model`, `group`, `notes` and `tool_count` (alias `tools`, default 1). Comma,
semicolon and tab separators are detected;
the file must be UTF-8 (max 1 MiB, 1000 rows). **Check file** shows per row
whether it will be created, already exists (names compare case-insensitively)
or is invalid; nothing is saved until **Import**. Assign agents afterwards.

Groups are free text on each printer. Filters list the groups in use with their
number of active printers, and group inputs suggest existing names.

## User printer overview

The **Printers** menu shows current state, filename, progress and nozzle/bed
temperatures. Filter by group or page through the inventory. Open a printer for
identity, firmware, print duration, active tool and filament usage.

| Permission | Access |
| --- | --- |
| `printers:read` | Overview, current status and live subscriptions |
| `printers:details` | Additional details, job history and printer log; also requires read access |
| `printers:operate` | Hold, decommission, notes and pause/resume/cancel |
| Superuser | Full access, including inventory management |

The default `viewer` role receives read access; `user` and `admin` receive both
permissions. Assign permissions through role/user administration. There are no
per-user printer assignments.

Live updates use WebSockets with a five-second HTTP fallback while disconnected.
Readings older than 90 seconds are marked outdated. Offline, unknown or unavailable
status does not prove that a printer has stopped printing. If Redis is unavailable,
inventory remains visible without live data. Live readings are not durable history.

## Tool and material details

Active tool identifies the printer's extruder. Filament usage is the job total in
millimetres as reported by the printer; per-tool usage of recorded prints is
described under [Spool inventory](#spool-inventory-spoolman-or-filaman).
Custom Moonraker object subscriptions must include `toolhead: [extruder]` to
report tool changes.

Creality variants expose connected Nexus/CFS material slots and current/last slot
selection. Per slot, the *Material* tab shows the material (RFID code translated
via [materials.py](../backend/app/modules/printers/materials.py); unknown codes
appear as "Code …"), the color and the remaining amount in percent; per unit
(T1–T4) the temperature and humidity. Units without a `state` field (K2 CFS)
are recognized by their slot lists. Remaining amount and environment require an
updated agent. Selection does not confirm that filament is physically loaded. Material,
color and spool identifiers remain provider values, separate from application
inventory. Missing readings stay unknown. These fields require `printers:details`.

## Job history on request

Open **Job history** to load the printer's records. Paging and **Refresh** request
new data; history is not polled or stored as an application job ledger.

History requires read and detail permissions, exactly one enabled online agent
assignment with applied configuration, and `moonraker.history` in the instance's
`allowed_actions`. The agent must advertise this capability. Existing allowlists
are not expanded automatically.

Jobs show filename, state, timestamps, duration and filament usage. If loading
fails, check agent connectivity, assignment, permissions and allowed actions, then
retry.

## Recorded prints

The application records prints from live state reports in its own database, so
history survives Redis restarts and needs no agent round trip. A print starts when
a printer reports `printing` (or `paused`) and ends with `completed`, `cancelled`
or `failed` (printer error). A new file name while printing, or standby without a
final state, closes the open print as `interrupted`. Progress-only updates are
written at most every 30 seconds. Prints that happen while the backend or agent
is down are not recorded; **Load history from the printer** in the *Job history*
tab still queries Moonraker directly.

Each transition publishes a `printers.print_*` [domain event](events.md), so
[event rules](jobs.md#webhooks-and-event-rules) can send webhooks, e.g. on
`printers.print_completed` or `printers.print_failed`, optionally filtered by
`group` or `printer_name`.

**Print history → Import CSV** (superusers) adds finished prints, e.g. from
OctoPrint or PrusaLink, which keep no job history, or from another tool. Columns:
`printer` (name) or `printer_id`, `filename` and `started_at` (required);
optional `finished_at`, `state` (`completed`, `failed`, `cancelled`,
`interrupted`; default `completed`), `print_hours` or `print_duration`
(seconds), `filament_mm`, `material_g`, `material`, `energy_kwh`, `message` and
`id`. Times are ISO 8601; without an offset UTC is assumed. The print history
CSV export can be imported as is. Rows matching a recorded print (same `id`, or
same printer, file name and start within two minutes) are skipped. Costs are
calculated; filament is never booked to the spool inventory. **Check file**
previews every row before **Import** (max 1 MiB, 10 000 rows).

When a printer drops out during a print (no connection for five minutes while
printing or paused), `printers.offline` can be sent as a notification; going
offline while idle is not reported.

## Operating printers

Users with `printers:operate` (roles `user` and `admin`; superusers always) see
actions on the printer detail page:

| Action | Effect |
| --- | --- |
| Hold / Release | Marks a printer as needing attention (badge *Held*). Optional reason. |
| Decommission / Recommission | Hides the printer from the overview (*Show decommissioned* shows it). Live monitoring continues. Optional reason. |
| Pause / Resume / Cancel print | Sends the command through the assigned agent and waits up to 15 seconds for the result. |
| Add note | Free-text entry in the printer's *Log* tab. |

All actions are written to the printer log with the acting user's email and
publish a `printers.*` domain event. They do not change the inventory `version`.

Print control requires an online, applied agent assignment like job history,
plus `moonraker.pause`, `moonraker.resume` and/or `moonraker.cancel` in the
instance's `allowed_actions`. Existing allowlists are not expanded automatically,
and the agent must be updated to advertise these actions.

## Spool inventory (Spoolman or FilaMan)

One spool inventory can be connected: [Spoolman](https://github.com/Donkie/Spoolman)
(`SPOOLMAN_URL`, e.g. `http://spoolman:7912`) or
[FilaMan](https://github.com/Fire-Devils/filaman-system) (`FILAMAN_URL`, e.g.
`http://filaman:8000`, plus `FILAMAN_API_KEY`, a user API key from FilaMan's
profile with spool read and consumption permissions). With both URLs set,
`SPOOL_INVENTORY` (`spoolman`/`filaman`) selects one; otherwise startup fails.
The filament library page shows the inventory's status and active spools, and
superusers can **Import materials and colors** from its filaments into the
library (existing entries are kept).

Operators assign a spool to each printer tool in the printer's *Material* tab.
When the print tracker closes a print (completed, failed or cancelled), usage is
evaluated once per print and booked per tool:

- **Source:** the slicer's usage per tool, from the printed `.bgcode` file's
  metadata reported by the PrusaLink agent, otherwise from the uploaded
  [print file](#print-files) with the same file name. A length measured by the printer
  (Moonraker) scales it; otherwise completed prints count fully and others by
  progress. Without a print file, a measured length goes to tool 0 of
  single-tool printers; multi-tool printers then log that the split is unknown.
- **Booking:** Spoolman receives lengths (`PUT /api/v1/spool/{id}/use`). FilaMan
  books grams (`POST /api/v1/spools/{id}/consumptions`); lengths are converted
  with the spool's filament diameter and density, and without them nothing is
  booked.
- Recorded prints list each tool's amount and spool. Failed bookings are marked
  and noted in the printer log; they are not retried, so nothing is counted
  twice. Printing is never affected.

Assignments remember their inventory; after switching inventories they are kept
but ignored until reassigned. Do not assign a spool when Moonraker already reports
usage to Spoolman itself, or usage is counted twice. Usage is per tool, not per
CFS slot. FilaMan's Spoolman-compatible API is read-only and therefore not used.

**Low stock:** a spool is marked *Low* (spool list, dashboard cards) once its
remaining weight reaches its threshold, and `printers.spool_low` is sent once
when a booked print takes it there. The threshold is, in this order: the spool's
own value (*Low at* in the spool list, operators; empty inherits), the material's
value in the filament library, or *Low-stock threshold* in the spool inventory
settings (default 100 g). 0 disables the warning. Own values are stored per
inventory and spool id and included in the printer backup.

## Multi-tool printers (Prusa INDX, XL)

Set **Tools** in the printer settings (1–16; e.g. 8 for a Prusa Core One INDX).
The *Material* tab then shows one card per tool (T0 … T7) with loaded filament
and inventory spool; the dashboard lists the loaded tools. Tool numbers match
the slicer's tools. Production dispatch accepts a printer when any tool holds
the project's material and color.

PrusaLink's local API reports only the active hotend's temperature, no tool
index and no per-tool data (per-tool data is only sent to Prusa Connect).
For `.bgcode` prints, including prints started on the printer or from
PrusaSlicer, the agent reads the file's metadata blocks from the printer once
per job (`GET /usb/<file>`, stopping before the G-code, so only metadata and
thumbnails are transferred) and reports them with the printer state. Plain
`.gcode` keeps its statistics at the end of the file and is not read; for those,
send the print from **Print files** so the file is known. `.bgcode` files can be
sent only to PrusaLink printers. Tools remapped on the printer at print
start (Prusa tool mapping) are not visible to the application. Moonraker printers
report the active tool (`extruder`, `extruder1`, …), shown as *Active* on the card.

## Fleet overview

**Fleet** (`printers:read`) summarizes active printers for a wall display: live
state counts (printing, idle, paused, error, offline, held), prints finishing
soon, printers needing attention (error, paused, held, offline) and statistics
for the selected period from recorded prints: completed, failed (including
interrupted), success rate, utilization (recorded print time ÷ active printers ×
period), print hours and filament. It refreshes every 15 seconds; **Full screen**
hides the filters. Prints not recorded by the application are not counted.

## Filament library

Superusers maintain materials and colors (with optional hex swatch) under
**Administration → Filament library**. Operators (`printers:operate`) record the loaded
filament in a printer's *Material* tab; values must exist in the library and the
change is logged (`printers.material_changed`). Printers store names, so deleting
a library entry does not change printers until their filament is edited again.
This is manual bookkeeping, separate from material slots reported by the printer.

### Filament profiles

**Filament profiles** on the same page hold print settings per filament product:
manufacturer, material, color, diameter, density, nozzle/bed/chamber
temperatures, fan range, drying, max volumetric speed, flow ratio, pressure
advance, spool weights and price per kg (`/api/v1/filament-profiles`; read with
`printers:read`, changes by superusers). They are the basis for NFC tags and
slicer presets.

- **Without a spool inventory** profiles are local and created in the app.
- **With FilaMan or Spoolman** the inventory leads: *Sync* caches its filaments
  as profiles (filaments deleted there are removed), new filaments are created
  there. Editing a field the inventory stores writes it there first; fields it
  does not store (e.g. drying or pressure advance with Spoolman, notes) are kept
  locally and survive syncs. Manufacturer and color are relations in FilaMan
  (manufacturer in Spoolman) and are changed there. Both store the price per
  spool, so the price per kg needs the filament weight. Spoolman stores one
  temperature each, mapped to the upper bound.

**Profiles on printers and in costs.** Each printer tool has a filament
profile. With an inventory it follows the assigned spool: the spool's filament
selects its synced profile (sync first; spools assigned before syncing are
linked when their next print is recorded). Without an inventory, or to
override, choose it in the printer's *Material* tab next to material and color.
Each recorded print stores the tool's profile in its filament usage, and the
cost uses the profile's price per kg, density and diameter, falling back to the
material's values and the cost defaults. The spool list shows each spool's
profile.

### OpenPrintTag (NFC)

Profiles can be written to and read from [OpenPrintTag](https://specs.openprinttag.org)
NFC-V tags (ICODE SLIX2). The app produces and reads tag images; writing and
reading the physical tag is done with an NFC tool for now.

- **Tag** (NFC icon on a profile) shows the standard fields of the profile, the
  space used and missing recommended values, and downloads the tag image
  (`.bin`, from the capability container; SLIX2 312 bytes by default). Fan,
  flow ratio, pressure advance and price are not part of the specification and
  are not written. The main section holds brand, material type and name (incl.
  color), color, density, diameter, temperatures, drying, weights and article
  number; an empty auxiliary region is reserved for printers' usage data.
- **Read tag dump** accepts a binary image, a hex dump or a Flipper NFC file and
  shows all fields, usage data (remaining weight), links and unknown keys. The
  matching profile is found by the tag's material UUID, which the
  specification derives from brand and material name, so a profile with the
  same manufacturer, name and color as the manufacturer's tag matches it.
  Without an inventory, a profile can be created from the tag.

API: `GET /filament-profiles/{id}/openprinttag[.bin]?capacity=`,
`POST /filament-profiles/openprinttag/read` (`printers:read`).

#### NFC reader on an agent

A PC/SC reader next to an agent (tested target: HID OMNIKEY 5422) reads and
writes tags directly. On Linux the agent needs the `pcscd` service (packages
`pcsclite`, `ccid`); no Python package is required. The module is optional: it only starts
for a configured `nfc` instance and loads the PC/SC library on first use. In
containers use the `agent-nfc` image and mount the host's `/run/pcscd` (the
reader stays on the host's pcscd; with a polkit-enabled pcscd, e.g. on Arch,
rootful containers may need a polkit rule). Add an instance to the
agent configuration:

```json
{"id": "<uuid>", "name": "Omnikey", "plugin": "nfc",
 "allowed_actions": ["nfc.read", "nfc.write"],
 "config": {"reader": "", "poll_interval": 0.5}}
```

`reader` is part of the reader name (empty picks the first contactless reader,
e.g. `5422CL`); `poll_interval` reports placed/removed tags as `nfc.tag` events
(0 disables). **Read tag** in the filament library decodes the tag on the
reader; **Write to tag** in a profile's tag dialog (`printers:operate`) writes
the profile. Writing reads the tag first, asks before replacing existing data,
uses the tag's memory minus 8 bytes as capacity (SLIX2: 312 bytes), writes only
changed blocks bound to the UID just read, verifies each block and is recorded
in the audit log. Tags smaller than 64 bytes (e.g. ICODE SLIX-L) are refused.
API: `GET /nfc/readers`, `POST /nfc/{instance_id}/read`,
`POST /nfc/{instance_id}/write`.

## Print files

**Print files** (`printers:read`; upload, edit, delete and send with
`printers:operate`) stores sliced `.gcode` and Prusa binary `.bgcode` files in
the file storage (see below; limit `PRINT_FILE_MAX_BYTES`).
On upload, slicer comments from PrusaSlicer, OrcaSlicer/Bambu Studio and Cura (or
the `.bgcode` metadata blocks) provide printer model, material, estimated time,
filament and layer height. Multi-tool files also record material, color and
usage per tool (`tools`); totals are the sum over all tools. Compressed `.bgcode`
metadata must use Deflate (PrusaSlicer's default); Heatshrink metadata is
skipped. A file name starting with `12x ` sets 12 parts per plate. Missing
values can be edited.

**Send** (from the file list or *Print file…* on a printer) asks the printer's
agent to download the file and upload it to Moonraker, optionally starting the
print. The request waits up to `PRINT_SEND_TIMEOUT_SECONDS`. The dialog warns
when model or loaded material differ from the file's metadata, or the printer is
busy or held. Requirements:

- `moonraker.print_file` in the instance's `allowed_actions` and an updated agent.
- The agent must reach the backend. The download URL uses the URL the browser
  used, or `PRINT_FILES_PUBLIC_URL` (e.g. `http://192.168.1.10:8000`) when agents
  reach the backend under another address.
- Downloads are authorized by a signed token valid for 15 minutes. The URL is
  part of the queued command and visible to administrators in agent messages.

### File storage

Contents are stored once per SHA-256 in the backend chosen by `STORAGE_BACKEND`:
`local` (directory `STORAGE_DIR`, can be a NAS mount) or `s3` (S3-compatible:
AWS, MinIO, Garage, Hetzner; `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_PREFIX`, keys,
`S3_ADDRESSING_STYLE`). Downloads always go through the backend, so agents only
need to reach the app. Uploads are staged locally (`STORAGE_STAGING_DIR`) to
compute the hash. **App settings → Storage** shows backend, location, files and
size per namespace and free disk space; settings are environment-only.

To move to S3: set the `S3_*` variables and `STORAGE_BACKEND=s3`, run
`uv run python -m app.core.storage.migrate` (`--dry-run` to preview, `--source`
for another directory) and restart. Existing blobs are skipped, so the command
can be repeated after stopping the app; each file is checked against its hash
and the local copy is left untouched.

### Moonraker without WebSocket

Identity, history and print control use the Moonraker WebSocket when it is
connected and the equivalent HTTP API otherwise. File uploads always use HTTP.

## Backup and restore

Superusers download a JSON backup under **Printer management → Backup**:
printers, recorded prints, printer log, filament library and print file records.
Printer credentials are included only when chosen; the file then contains API
keys in plain text. The JSON backup holds no file contents; the ZIP archive
also contains the referenced print files and works with every storage backend.

**Restore** is additive: records are matched by ID, missing ones are created and
existing ones skipped. *Overwrite existing records* updates them with backup
values, except printer connection settings, which are never replaced (agent
assignments stay valid). Nothing is deleted. Printers restored without
credentials need their API keys re-entered.

## API and integration

| Endpoint | Purpose |
| --- | --- |
| `/api/v1/printers` | Superuser inventory CRUD; lists support `skip`, `limit` and `group` |
| `/api/v1/printer-dashboard/` | Permission-filtered dashboard snapshot with the same filters; `include_inactive=true` adds decommissioned printers |
| `/api/v1/printer-dashboard/{id}/jobs` | Recorded prints (`printers:details`) |
| `/api/v1/printer-dashboard/{id}/log` | `GET` printer log (`printers:details`), `POST {note}` (`printers:operate`) |
| `/api/v1/printer-dashboard/{id}/operations/{hold,release,decommission,recommission}` | Operational state, optional `{note}` (`printers:operate`) |
| `/api/v1/printer-dashboard/{id}/control/{pause,resume,cancel}` | Print control via the agent (`printers:operate`) |
| `/api/v1/printer-dashboard/{id}/material` | `PUT {material, color, tool}` loaded filament of a tool, default 0 (`printers:operate`) |
| `/api/v1/printers/import` | `POST` CSV (`multipart`, field `file`), `dry_run` default true; superusers |
| `/api/v1/printer-dashboard/groups` | Groups in use with printer and active counts (`printers:read`) |
| `/api/v1/printer-dashboard/summary` | Fleet summary; `group`, `period_hours` (`printers:read`) |
| `/api/v1/print-files/` | Print file library; upload (`multipart`, field `file`), `PATCH`, `DELETE`, `/{id}/download` |
| `/api/v1/printer-dashboard/{id}/print` | `POST {file_id, start}` send a print file (`printers:operate`) |
| `/api/v1/printer-backup/` | `GET` backup (`include_credentials`), `POST /restore` (`overwrite`); superusers |
| `/api/v1/spool-inventory/status`, `/spools`, `/import-filaments` | Spoolman/FilaMan status and spools (`printers:read`); library import for superusers |
| `/api/v1/printer-dashboard/{id}/spool` | `PUT {spool_id, tool}` assign an inventory spool to a tool, default 0 (`printers:operate`) |
| `/api/v1/filaments/` | Filament library (`printers:read`); `types`/`colors` create/delete for superusers |
| `/api/v1/rpc/ws` | Shared authenticated JSON-RPC connection for live updates and history |

Inventory updates require the current `version`; stale writes return 409. Reload
and reapply changes. Omitted/null `provider_parms` preserves stored settings, an
object replaces them, and `{}` clears them. `merge_provider_parms: true` merges
nested settings for the same provider; null clears individual values. Changing
provider or variant requires explicit parameters.

RPC clients authenticate with `auth.login`, then use `printers.list`,
`printers.subscribe`, `subscriptions.unsubscribe` and `printers.history`.
`printers.changed` delivers live updates. Reconnects require new subscriptions.
The shared frontend client handles reconnects and restores subscriptions.

Agents report versioned, provider-independent identity, state and connection
snapshots. Manual inventory fields are never overwritten by detection. Contract
sources are [agent/printers.py](../backend/agent/printers.py) and
[printers/wire.py](../backend/app/modules/printers/wire.py).

# Printers

[Documentation](README.md) · [Agents](agents.md) · [User guide](user-guide.md)

## Manage and connect printers

Under **Admin → Printer management**, superusers create and edit printers with a
name, model, group, notes and connection settings. Moonraker is the supported live
provider. Variants are `default`, `creality` and `creality_nexusp`.
Other providers can be stored in inventory but have no live
adapter yet.

Enter the Moonraker URL and optional API key. Editing preserves stored connection
settings; an empty API-key field keeps the existing key. **Remove API key** clears
it. **Replace connection settings** requires the complete configuration; an empty
key then removes authentication. Credentials are excluded from read responses.

Assign printers under **Admin → Agents → Details → Assigned printers**. The backend
supplies their connection settings to the agent. Printer edits update assigned
agent configurations; deleting a printer removes its instances. Detected names,
models and firmware remain separate from manually entered inventory fields.

See [Moonraker instances](agents.md#moonraker-printer-instances) for agent setup and
[WebSocket subscriptions and logging](agents.md#websocket-subscriptions-and-logging)
for connection settings, captured events and logging.

## User printer overview

The **Printers** menu shows current state, filename, progress and nozzle/bed
temperatures. Filter by group or page through the inventory. Open a printer for
identity, firmware, print duration, active tool and filament usage.

| Permission | Access |
| --- | --- |
| `printers:read` | Overview, current status and live subscriptions |
| `printers:details` | Additional details and job history; also requires read access |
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
millimetres, without per-tool or per-spool accounting. Custom Moonraker object
subscriptions must include `toolhead: [extruder]` to report tool changes.

Creality variants expose connected Nexus/CFS material slots and current/last slot
selection. Selection does not confirm that filament is physically loaded. Material,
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

## API and integration

| Endpoint | Purpose |
| --- | --- |
| `/api/v1/printers` | Superuser inventory CRUD; lists support `skip`, `limit` and `group` |
| `/api/v1/printer-dashboard/` | Permission-filtered dashboard snapshot with the same filters |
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

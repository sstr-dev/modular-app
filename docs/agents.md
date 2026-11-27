# Agents

[Documentation](README.md) · [Settings](settings.md) · [Events](events.md)

## Start an agent

1. Create an agent in **Administration → Agents** and download its registration JSON.
2. Copy [`.env.example`](../backend/agent/.env.example) to `backend/agent/.env`.
   Set `AGENT_ENROLLMENT_FILE` to the downloaded file.
3. From `backend/`, run `python -m agent.main` with the backend Python environment.

In containers, use the `modular-app-agent` image (tag suffix `-nfc` for NFC
readers; amd64 in the registry, arm64 only as a local build) or build it with `compose.app.yml`
(profiles `agent`/`agent-nfc`, volume `/app/backend/.agent`); see
[Containers](operations.md#containers) and `backend/agent/.env.example`.

### Python package

Without Docker (e.g. on a Raspberry Pi next to the printers), install the
package `modular-app-agent` from the PyPI registry of the Forgejo instance; CI
publishes it for every release tag. It needs Python 3.14 and installs the
command `modular-app-agent`. With a system Python 3.14:

```sh
python3.14 -m venv /opt/modular-agent
/opt/modular-agent/bin/pip install \
  --index-url https://<forgejo-host>/api/packages/<owner>/pypi/simple/ \
  --extra-index-url https://pypi.org/simple/ modular-app-agent
```

Without one (e.g. older Raspberry Pi OS), uv downloads Python 3.14 itself:
`uv tool install --python 3.14 --index https://<forgejo-host>/api/packages/<owner>/pypi/simple/ modular-app-agent`
(command then in `~/.local/bin`). Private packages need credentials in the
index URL or a `.netrc`.

Settings are environment variables (`AGENT_*`, see
[`.env.example`](../backend/agent/.env.example)); relative paths such as
`.agent/credentials.json` resolve against the working directory, so run it in a
fixed directory. A systemd unit:

```ini
[Unit]
Description=modular-app agent
After=network-online.target
Wants=network-online.target

[Service]
User=agent
WorkingDirectory=/var/lib/modular-agent
EnvironmentFile=/etc/modular-agent.env
ExecStart=/opt/modular-agent/bin/modular-app-agent
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`/etc/modular-agent.env` holds `AGENT_BACKEND_URL=…` and, for the first start,
`AGENT_ENROLLMENT_FILE=…`. For NFC readers install the PC/SC daemon (Debian/Raspberry
Pi OS: `pcscd libpcsclite1 libccid`; Arch: `pcsclite ccid`). Update with `pip install --upgrade modular-app-agent` and restart.
The package is built from `backend/agent/` (`backend/agent/pyproject.toml`;
locally: `AGENT_VERSION=1.2.3 uv build backend/agent`).

Registration works once and expires after ten minutes. Credentials are saved in
`.agent/credentials.json` for subsequent starts. Remove the enrollment file/token
after registration. Use `--enrollment-file` to register again.

The agent opens an outbound WebSocket connection. The backend URL includes
`/api/v1/agents`; HTTP/HTTPS, hostnames and IP addresses are supported.

## Administration

The agent detail panel contains name/type editing, registration, enable/disable,
JSON configuration, ping and recent messages. The telemetry checkbox shows the
latest message per agent. Module names come from `hello.capabilities`; changing
`agent_type` only changes the label.

Every agent reports its version when it connects (`agent_version` in the hello
payload): `APP_VERSION` in container images, the installed package version, or
`dev` for a source checkout. The agent list and the detail panel show it
(`agent_version` in the API; empty for agents older than this field); `system.info`
returns it too.

The JSON editor replaces the configuration. Revision conflicts preserve the draft
until reload. Changed configuration waits for active commands and transfers;
reconnecting with unchanged configuration keeps modules running.

Disabling revokes access and cancels queued commands, but does not stop running
actions. Re-enabling reuses the credential; registration rotation replaces it.

**Topology** (button next to *List*) draws the connections read-only: this
app → agents → the printers and readers they run → the printers' cameras, and
the stations. A dot shows the state (green online, yellow enabled but not
connected, grey disabled; for printers the last connection state), a badge
*config error* or *pending* an agent whose configuration failed or is not
applied yet. Printers that no agent is configured for hang directly under the
app, marked *no agent*. Click an agent for its details, a printer or camera
for the printer page; *Find* jumps to an item.

## Settings

### Agent `.env`

The agent reads `backend/agent/.env`. Relative paths use the working directory.
Priority: CLI → environment → `.env` → enrollment file → defaults.
Stored credentials supply an unset backend URL and agent ID; explicit values must match.

| Environment / `.env` | CLI option | Purpose / default |
| --- | --- | --- |
| `AGENT_BACKEND_URL` | `--backend-url` | Agent API URL; default `http://127.0.0.1:8000/api/v1/agents` |
| `AGENT_ENROLLMENT_FILE` | `--enrollment-file` | Registration JSON path |
| `AGENT_ID` | — | Agent UUID for direct enrollment |
| `AGENT_ENROLLMENT_TOKEN` | — | One-time token for direct enrollment |
| `AGENT_CREDENTIAL_FILE` | `--credential-file` | Persistent credentials; `.agent/credentials.json` |
| `AGENT_CACHE_FILE` | `--cache-file` | Local SQLite cache; `.agent/cache.sqlite3` |
| `AGENT_MAX_MESSAGE_BYTES` | — | Maximum JSON message size; 4194304 bytes (4 MiB) |
| `AGENT_SEND_TIMEOUT_SECONDS` | — | WebSocket send timeout; 30 seconds |
| `AGENT_COMMAND_CONCURRENCY` | — | Concurrent command executions; 4 |
| `AGENT_TRANSFER_DIRECTORY` | — | Module-scoped partial/completed files; `.agent/transfers` |
| `AGENT_TRANSFER_CHUNK_BYTES` | — | HTTP streaming block size; 1048576 bytes (1 MiB) |
| `AGENT_LOG_FILE` | `--log-file` | Optional general JSONL log file |
| `AGENT_LOG_EVENTS_FILE` | `--log-events-file` | Optional separate JSONL file for event-tagged logs, including WebSocket send/receive; excludes these from general log and console. Use `{event}` in the filename (e.g. `.agent/logs/moonraker-{event}.jsonl`) for independently rotating files per event; unsafe filename characters are percent-encoded. |
| `AGENT_LOG_CONSOLE` | `--log-console` / `--no-log-console` | Default true; disabling requires a general log file |
| `AGENT_LOG_MAX_BYTES` | `--log-max-bytes` | Rotation size per file, default 10485760 bytes |
| `AGENT_LOG_BACKUP_COUNT` | `--log-backup-count` | Rotated backups per file, default 5 |
| `AGENT_LOG_LEVEL` | `--log-level` | `DEBUG`, `INFO`, `WARNING`, `ERROR`; default `INFO` |

### Backend environment

Redis URL priority: `AGENT_COMMS_URL` → `WORKER_TRACKING_URL` → `CELERY_BROKER_URL`.

| Setting | Default | Purpose |
| --- | --- | --- |
| `AGENT_MAX_MESSAGE_BYTES` | `4194304` | Maximum JSON message size; match the agent setting |
| `AGENT_MAX_COMMAND_SECONDS` | `86400` | Maximum requested command deadline in seconds |
| `AGENT_SEND_TIMEOUT_SECONDS` | `30` | WebSocket send timeout in seconds |
| `AGENT_COMMS_URL` | `WORKER_TRACKING_URL`, then `CELERY_BROKER_URL` | Optional separate Redis URL, e.g. `redis://localhost:6379/2` |
| `AGENT_COMMS_PREFIX` | `modular-app:agents` | Key namespace |
| `AGENT_COMMS_RETENTION_SECONDS` | `900` | Receive buffer retention, 60–86400 seconds |
| `AGENT_COMMS_LIMIT` | `200` | Maximum buffered messages per agent, 1–2000 |

Set message limits on both sides and on the ASGI server/proxy. Uvicorn uses
`--ws-max-size`. Configuration is limited to 64 KiB; capabilities to 16 KiB.
The incoming rate limit is 100 messages per ten seconds; the agent send queue holds 128.

## Storage

| Store | Contents |
| --- | --- |
| Backend SQL | Identity, credential hashes, configuration, administrative audit |
| Backend Redis | Latest telemetry per agent, events, presence, commands/results |
| Agent SQLite | Configuration and module state: namespace, key, JSON value |
| Agent RAM | Command results and duplicate detection |
| Agent files | Credentials and partial/completed transfers |

SQLite values remain until replaced/deleted. Existing cache files are upgraded
without deleting values. Commands and keepalives never write to SQLite.

Redis keeps one telemetry message per agent across all topics and instances.
Events expire after `AGENT_COMMS_RETENTION_SECONDS`; commands/results expire at
their deadline plus that retention. Receive capacity is `AGENT_COMMS_LIMIT`;
command capacity is `max(100, AGENT_COMMS_LIMIT)`, with at most 100 outstanding.
A full command buffer rejects submissions. Redis failure has no SQL fallback.

## Commands

Commands need an enabled agent, matching desired/applied revisions and an allowed
action. `expires_in` includes queue time: default 60 seconds, minimum 5, maximum
`AGENT_MAX_COMMAND_SECONDS`. Command input reserves 1 KiB of the message limit
for the envelope.

Redis marks commands `sent` before delivery. They are not automatically resent.
At the deadline, queued commands become `expired`; unanswered commands become
`unknown`. Check device state before replacing an uncertain command.

Retry requests with the same ID and content. Changed content with a retained ID
returns 409. Use new IDs for new actions.

Commands run separately from socket reads and heartbeats. Modules must support
concurrent calls. Reconnect/token renewal preserves running work; shutdown cancels it.
Results stay in RAM, capped at 1,000 entries. Up to 100 pending results are resent
after reconnect. Restart clears them; acknowledged entries can be evicted.

## Module development

Start with [example.py](../backend/agent/modules/example.py) and its
[configuration](../backend/agent/examples/configuration.json).

`instances` (alias `modules`) assigns a UUID, name, plugin, enabled flag, `config`,
`credential_refs` and `allowed_actions` to each instance. One plugin can have
multiple instances. Root `allowed_actions` controls the implicit system module.
Instance actions must use the plugin's topic namespace. Disabled instances do not run.
Legacy `plugins`/`devices` input remains accepted.

Register a `ModuleDefinition` in `modules/__init__.py` or pass it to `AgentRuntime`:

- Factory: validate configuration and construct the module.
- `run(emit)`: open connections, emit data and clean up on cancellation.
- `execute(topic, payload)`: execute an allowed command.

`ModuleContext` supplies the instance, cache namespace, logger and transfers.
Configuration supports up to 100 assignments and is validated before replacing tasks.
The wire field `device_id` identifies an instance; incoming data and HTTP commands
also accept `instance_id`. Omit it for agent-level commands.

Built-in modules:

| Module | Purpose | Actions |
| --- | --- | --- |
| `system` | Implicit agent module; config `report_interval` (5–3600 s, default 30) and `label` | `system.ping`, `system.info` |
| `moonraker` | Klipper printers over the Moonraker WebSocket (HTTP fallback) | `info`, `history`, `pause`, `resume`, `cancel`, `print_file`, `home`, `temperature`, `speed` |
| `octoprint` | OctoPrint REST polling | `info`, `print_file`, `pause`, `resume`, `cancel`, `home`, `temperature`, `speed` |
| `prusalink` | PrusaLink REST polling, `.bgcode` metadata of the running job | `info`, `print_file`, `pause`, `resume`, `cancel` |
| `nfc` | PC/SC NFC reader ([Filaments](filaments.md#nfc-reader-on-an-agent)) | `nfc.info`, `nfc.read`, `nfc.write` |
| `example` | Template for new modules | `example.echo` |

Printer actions are namespaced by module (`moonraker.pause`, `prusalink.print_file`, …).
Credential-reference resolution (`credential_refs`) is not implemented; printer
credentials come from the printer inventory.

### Printer instances

One agent can run many printer instances (Moonraker, OctoPrint, PrusaLink).
Create each printer under **Administration → Printer management** with its
provider, connection settings and, for Moonraker, the variant `default`,
`creality` or `creality_nexusp` (see [Printers](printers.md#manage-and-connect-printers)).

In **Administration → Agents → Details → Assigned printers**, select one or more
printers and save the assignments. Search matches names, groups, providers and
variants; select/deselect-all applies only to the filtered results. Existing
instance IDs, settings and disabled flags are retained, as are unrelated modules.
New instances start without allowed actions; choose them per printer in the same
dialog. Only actions the connected agent advertises can be enabled; the backend
refuses unknown actions because the agent would reject the whole configuration.
Revision conflicts preserve the selection until an explicit reload.

Alternatively, in the agent JSON configuration, add one `instances` entry per printer:
give it a unique instance UUID, set `plugin` to the printer's provider, and set
`config.printer_id` to the printer UUID. Optional `config.report_interval`
(identity reports) is 5–3600 seconds (default 60); OctoPrint and PrusaLink also
take `config.status_interval` (state polling, 1–300 seconds, default 5).
All Moonraker variants use the Moonraker JSON-RPC WebSocket. Creality variants
additionally subscribe to `box` (CFS material slots) when the printer exposes it.
Proprietary legacy Creality or NexusP protocols are not implemented.

The backend fills the instance name from inventory and resolves `printer_version`,
`provider_variant` and `provider_parms` immediately before socket delivery.
These managed settings must not be copied into the agent editor: supplied values
are replaced by inventory values and omitted from saved administrative config.
The resolved configuration, including credentials, is cached locally by the agent;
protect its SQLite cache as well as its credential file.

Inventory edits atomically advance every referring agent's configuration revision.
Deleting a printer removes its referring instances. Provider changes switch the
instance plugin and clear allowed actions; a missing driver rejects configuration.
A changed configuration restarts modules after commands and transfers finish. Each printer has its own connection and retry
loop, so an unreachable printer does not prevent others from reporting.

Moonraker uses JSON-RPC `printer.info` while connected and `GET /printer/info`
when disconnected, with optional `X-Api-Key` authentication and no redirects or
environment proxies. It reports hostname as `detected_name` and
Klipper software version as `detected_version`; this endpoint does not identify
the physical printer model. Reports repeat at the configured interval and failed
requests retry with exponential backoff up to 30 seconds. Agent clocks must use
correct UTC time. The backend checks the current enabled instance, printer version,
applied configuration and observation time before accepting detected fields.
Old reports cannot overwrite newer observations; identity reports do not increment
configuration revisions.

### WebSocket subscriptions and logging

The printer connection form exposes WebSocket enable/disable, optional endpoint,
object subscriptions, capture filters and logging controls. These settings are
stored under `provider_parms.websocket`, and flow to each assigned module with
its other printer settings. Existing credentials and settings are preserved unless
explicitly replaced in the form. The advanced JSON editor supports all options.

| Field | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Persistent socket; false retains HTTP identity polling only |
| `url` | derived | `ws`/`wss` base URL plus `/websocket`, preserving the base path; optional explicit full endpoint |
| `objects` | defaults | Object name → null (all fields) or field-name list; `{}` subscribes to none |
| `capture_events` | status + Klippy lifecycle | Exact notification names, or `*`; `[]` forwards no notifications |
| `request_timeout` | 30 | Seconds before an unanswered RPC fails |
| `ping_interval` | 30 | WebSocket ping interval and pong timeout, seconds |
| `status_interval` | 2 | Minimum interval between merged status snapshots, seconds |
| `logging.send` | `false` | Log outgoing RPC requests |
| `logging.receive` | `false` | Log incoming responses and notifications |
| `logging.events` | `["*"]` | Independent exact method/event filter; * excludes notify_status_update (select it explicitly); empty list disables wire logs |
| `logging.payload` | `false` | Opt into redacted payload text, bounded to 4096 characters |
| `logging.level` | `INFO` | DEBUG, INFO or WARNING; still subject to the agent's global log level |

Default objects are `print_stats`, `virtual_sdcard`, `extruder`, `heater_bed`,
`webhooks`, `toolhead` (`extruder`, for tool changes) and `exclude_object`
(`current_object`), plus `box` for Creality variants. Every other temperature
object the printer reports (further extruders, chamber, sensors) is added with
`temperature` and `target`. Object discovery excludes unavailable objects before
subscribing. Initial snapshots and incremental changes are merged
per printer. Reconnect and Klippy-ready events rebuild subscriptions; disconnects
clear cached state. RPC responses are correlated by ID independently of notification
filters. Pending calls fail on disconnect; reader/consumer tasks close on cancellation.
Socket frames are capped at 1 MiB and the notification queue at 128 entries;
queue overflow reconnects and obtains a fresh snapshot instead of silently losing deltas.

Default captured events are `notify_status_update`, `notify_klippy_ready`,
`notify_klippy_shutdown` and `notify_klippy_disconnected`. Merged status
updates are converted into the provider-independent printer state
([agent/printers.py](../backend/agent/printers.py): state, job, progress,
temperatures, layers, material slots) and sent as `moonraker.status` events.
Other selected notifications produce `moonraker.notification` with their
original `method` and `params`. Lifecycle health always produces
`moonraker.connection` (online or offline), even if notification capture
excludes lifecycle events. OctoPrint and PrusaLink send the same
`<module>.status`, `<module>.info` and `<module>.connection` events from
polling. These are instance-scoped agent events, not the single per-agent
telemetry slot; the backend turns them into the live dashboard and recorded prints.

Wire logging is independent of capture. A notification may be logged without
being forwarded, or forwarded without being logged. Response logs use the original
request method, so `printer.objects.subscribe` selects subscription replies as well
as requests. Logs include printer and instance IDs, direction and method/event.
Credentials are never included in default metadata logs. Opt-in payload logging
masks the configured API key and credential-like fields; payloads are depth/size
bounded. Raw transport debug logs remain disabled, including at global DEBUG.

Protocol reference: [Moonraker printer information](https://moonraker.readthedocs.io/en/latest/external_api/printer/).

## Internal structure

The standalone agent follows the same separation of adapters, processing, wire
schemas and ORM models as the backend, without importing backend application code.

| Component | Responsibility |
| --- | --- |
| [runtime.py](../backend/agent/runtime.py) | Composition, enrollment and reconnect lifecycle |
| [transport.py](../backend/agent/transport.py) | WebSocket I/O, boundary decoding, task lifetime and emitter attachment |
| [processor.py](../backend/agent/processor.py) | Typed message dispatch, configuration application/acknowledgements, heartbeats, bounded outgoing queue and result acknowledgements |
| [commands.py](../backend/agent/commands.py) | Typed command execution, permissions, deadlines, concurrency and deduplication |
| [schemas.py](../backend/agent/schemas.py) | Pydantic configuration and incoming/outgoing wire contracts; no ORM dependency |
| [models.py](../backend/agent/models.py) | Independent SQLite cache ORM models; existing schema imports remain compatibility aliases |
| [module_manager.py](../backend/agent/module_manager.py) | Plugin instances, configuration and module/transfer lifecycle |
| [printers.py](../backend/agent/printers.py) | Provider-independent printer report schemas; kept in sync with `app/modules/printers/wire.py` (a test checks parity) |
| [modules/](../backend/agent/modules/) | Built-in modules (`system`, `moonraker`, `octoprint`, `prusalink`, `nfc`, `example`) |

New code imports wire types from `agent.schemas`. Incoming messages are validated
before dispatch, including size, protocol version, discriminated message type,
UUIDs and timezone-aware command deadlines. Invalid configuration content produces
`config.rejected`; invalid protocol envelopes terminate the connection. Commands
and module instances outlive socket sessions; acknowledgement tracking and queued
telemetry are session-scoped. Cancelling a configuration waiter does not cancel
running commands. Configuration application waits for commands and transfers.

## File transfers

Use `context.transfers`. File content streams over HTTP; Redis carries status only.
Modules choose permitted URLs and provide authentication headers. Redirects and
environment proxies are disabled.

| Method | Result |
| --- | --- |
| `start_download(url, ...)` | Starts/resumes a download; returns its UUID |
| `start_upload(transfer_id, url, ...)` | Uploads a completed file using PUT/POST |
| `status(transfer_id)` | State, bytes transferred and total size |
| `wait(transfer_id)` | Waits for completion; returns the local path |
| `cancel(transfer_id)` | Stops the operation; keeps partial downloads |
| `remove(transfer_id)` | Cancels and deletes files/metadata |

Both start methods accept `headers`, `timeout_seconds` (default 3600) and `progress`.
Downloads also accept `transfer_id` and an expected `sha256`; uploads accept `method`
(default PUT). HTTP inactivity times out after 30 seconds. Each module runs up to
two transfers and retains 100 status records. Remove completed files when no longer needed.

Resume downloads with the same URL, ID and checksum. Partial files survive restart;
status records do not. A strong ETag and HTTP Range response allow continuation;
otherwise download starts over. SHA-256, when supplied, is checked before completion.
Progress is reported about once per second and on exit.

Uploads send a raw body. Multipart and printer-specific resume belong in the adapter.
Interrupted uploads report `unknown` and are not automatically retried.

## HTTP API

Base path: `/api/v1/agents`. Administrative routes require a superuser.
Agent credentials authenticate enrollment/token endpoints and the socket only.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/` | Create identity with `name` and optional `agent_type` |
| GET | `/` | List identities, bounded `skip`/`limit` pagination |
| GET | `/{agent_id}` | Identity, online state, capabilities and configuration |
| PATCH | `/{agent_id}` | Update `name`, `agent_type` or `enabled` |
| POST | `/{agent_id}/enrollment` | Issue/rotate registration; revoke prior credentials |
| POST | `/enroll` | Exchange `agent_id` and one-time `enrollment_token` |
| POST | `/token` | Exchange `agent_id` and `credential` for 15-minute bearer token |
| PUT | `/{agent_id}/config` | Replace configuration using current `revision` |
| POST | `/{agent_id}/commands` | Queue permitted command; returns 202 |
| GET | `/{agent_id}/messages` | Most recent messages/commands, bounded `limit` |

## WebSocket v1

Connect to `/ws` with an Authorization Bearer header. JSON messages contain
`version=1`, UUID `id` and `type`.

| Direction | Type | Additional fields |
| --- | --- | --- |
| Backend → agent | `config` | `revision`, full `configuration` |
| Agent → backend | `hello` | `capabilities`: plugin names mapped to action lists; `payload.agent_version` |
| Agent → backend | `heartbeat` | None |
| Agent → backend | `config.applied` / `config.rejected` | `revision` |
| Agent → backend | `telemetry` / `event` | Namespaced `topic`, `payload`, optional `device_id` |
| Backend → agent | `command` | `topic`, `payload`, optional `device_id`, `expires_at` |
| Agent → backend | `command.result` | `command_id`, `status`, `payload` |
| Backend → agent | `ack` | `reply_to`, `accepted` |

Results use `succeeded`, `failed` or `unknown`. Stale configuration acknowledgements
receive `accepted=false`. A newer connection replaces the old session. Sixty seconds
without valid messages closes the socket; idle access checks run every two seconds.

## Domain events

| Event | Emitted after | Additional data |
| --- | --- | --- |
| `agents.config_updated` | Configuration commit | Revision |
| `agents.command_sent` | Successful WebSocket send | Command ID, topic, instance ID |
| `agents.data_received` | Accepted telemetry, event or command result | Message ID/type, topic, instance ID, command ID/status, payload |

All carry `agent_id`, `agent_type` and `occurred_at`. Subscribe through
`app.modules.agents.events.subscribe(scope, event, handler, agent_type=...,
message_type=...)`. The message-type filter applies to `agents.data_received` only.
Handlers receive `(event, data, caller)`; close the scope on shutdown.

Events run in the emitting API process, without replay or cross-worker delivery.
Accepted retries may emit again; deduplicate by message ID if needed. Filters do not
grant service access. The notification logger skips agent traffic.

## Logs

JSON logs go to stderr. Core logs omit credentials, configuration, message payloads
and exception text. Printer WebSocket payloads have a separate explicit, redacted
opt-in described above. Transport debug logging stays disabled at `DEBUG`.

Rejected backend acknowledgements remain warnings and include structured
`message_type`, `topic` and `revision` fields when available. Only metadata for
the latest 256 unacknowledged messages is retained; older or unknown IDs produce
a generic warning. Revision changes can cause expected rejections.

Log destinations are local agent settings in `backend/agent/.env`, not printer
provider parameters. Changes require an agent restart. Relative paths use the
process working directory. Without file settings, logs still go to stderr only.
Both files use the global log level and retain printer/instance/event identifiers.
The separate events file routes existing log records; it does not enable event
capture or wire logging. Printer send/receive, payload and event filters still
apply, including explicit selection of `notify_status_update` for status logging.

The API receive buffer retains only the newest `<module>.status` and
`<module>.info` snapshot per module instance and topic, including compaction of
older buffered records. Other events retain their bounded history. The agent
message view hides these snapshots by default; enable “Show latest telemetry and
printer snapshots” to inspect them. Agent file logging settings do not configure
this API buffer. Domain-event subscribers continue receiving incoming updates.

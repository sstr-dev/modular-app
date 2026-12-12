# Agent modules and protocol

[Documentation](../README.md) · [Agents](../guide/agents.md) · [Printer agent pattern](../architecture/printer-agent-pattern.md)

Writing agent modules, the agent's internal structure, file transfers, the agent HTTP API and the WebSocket protocol.

## Module development

Start with [example.py](../../backend/agent/modules/example.py) and its
[configuration](../../backend/agent/examples/configuration.json).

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
| `nfc` | PC/SC NFC reader ([Filaments](../guide/filaments.md#nfc-reader-on-an-agent)) | `nfc.info`, `nfc.read`, `nfc.write` |
| `example` | Template for new modules | `example.echo` |

Printer actions are namespaced by module (`moonraker.pause`, `prusalink.print_file`, …).
Credential-reference resolution (`credential_refs`) is not implemented; printer
credentials come from the printer inventory.

## Internal structure

The standalone agent follows the same separation of adapters, processing, wire
schemas and ORM models as the backend, without importing backend application code.

| Component | Responsibility |
| --- | --- |
| [runtime.py](../../backend/agent/runtime.py) | Composition, enrollment and reconnect lifecycle |
| [transport.py](../../backend/agent/transport.py) | WebSocket I/O, boundary decoding, task lifetime and emitter attachment |
| [processor.py](../../backend/agent/processor.py) | Typed message dispatch, configuration application/acknowledgements, heartbeats, bounded outgoing queue and result acknowledgements |
| [commands.py](../../backend/agent/commands.py) | Typed command execution, permissions, deadlines, concurrency and deduplication |
| [schemas.py](../../backend/agent/schemas.py) | Pydantic configuration and incoming/outgoing wire contracts; no ORM dependency |
| [models.py](../../backend/agent/models.py) | Independent SQLite cache ORM models; existing schema imports remain compatibility aliases |
| [module_manager.py](../../backend/agent/module_manager.py) | Plugin instances, configuration and module/transfer lifecycle |
| [printers.py](../../backend/agent/printers.py) | Provider-independent printer report schemas; kept in sync with `app/modules/printers/wire.py` (a test checks parity) |
| [modules/](../../backend/agent/modules) | Built-in modules (`system`, `moonraker`, `octoprint`, `prusalink`, `nfc`, `example`) |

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


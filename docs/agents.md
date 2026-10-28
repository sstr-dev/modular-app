# Agents

[Documentation](README.md) · [Settings](settings.md) · [Events](events.md)

## Start an agent

1. Create an agent in **Administration → Agents** and download its registration JSON.
2. Copy [`.env.example`](../backend/agent/.env.example) to `backend/agent/.env`.
   Set `AGENT_ENROLLMENT_FILE` to the downloaded file.
3. From `backend/`, run `python -m agent.main` with the backend Python environment.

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

The JSON editor replaces the configuration. Revision conflicts preserve the draft
until reload. Changed configuration waits for active commands and transfers;
reconnecting with unchanged configuration keeps modules running.

Disabling revokes access and cancels queued commands, but does not stop running
actions. Re-enabling reuses the credential; registration rotation replaces it.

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

The system module provides `system.ping`, `system.info`, `report_interval`
(5–3600 seconds) and `label`. Printer drivers, camera streaming and credential-reference
resolution are not implemented.

Internal components are [runtime.py](../backend/agent/runtime.py),
[transport.py](../backend/agent/transport.py), [commands.py](../backend/agent/commands.py)
and [module_manager.py](../backend/agent/module_manager.py).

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
| Agent → backend | `hello` | `capabilities`: plugin names mapped to action lists |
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
and exception text. Transport debug logging stays disabled at `DEBUG`.

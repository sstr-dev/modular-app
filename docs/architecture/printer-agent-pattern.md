# Printer Agent Pattern

[Documentation](../README.md) · [System overview](system-overview.md) · [Agents](../guide/agents.md)

Printers and NFC readers are run by an agent in the printer LAN. The agent
registers once, then keeps one outbound WebSocket to the API process. The
server never connects into the printer network.

```mermaid
sequenceDiagram
    participant Admin
    participant API as API process
    participant Redis
    participant Agent
    participant Printer

    Admin->>API: Create agent, download registration JSON
    Agent->>API: POST /enroll (agent_id, one-time token)
    API-->>Agent: Credential (stored in .agent/credentials.json)
    Agent->>API: POST /token (credential)
    API-->>Agent: Bearer token, 15 minutes
    Agent->>API: Open WebSocket /ws
    Agent->>API: hello (capabilities, agent_version)
    API-->>Agent: config (revision, configuration)
    Agent->>API: config.applied (revision)
    loop While connected
        Agent->>API: heartbeat
        Printer->>Agent: Status (push or poll)
        Agent->>API: telemetry / event
        API->>Redis: Latest telemetry, events
    end
```

## Overview

- **Enrollment** happens once: the registration expires after ten minutes, the
  agent keeps a credential and exchanges it for short-lived bearer tokens.
- **One WebSocket per agent.** A newer connection replaces the old session; 60
  seconds without valid messages close the socket.
- **Configuration** is pushed by the server with a revision. The agent applies
  it after running commands and transfers finish and answers `config.applied`
  or `config.rejected`.
- **Modules** (`moonraker`, `octoprint`, `prusalink`, `nfc`, `system`) run as
  instances from the configuration. Each instance lists its `allowed_actions`;
  the server only sends commands an instance allows.
- **File contents** never go over the WebSocket: transfers stream over HTTP,
  Redis carries only their status.

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Agent runtime | [`backend/agent/runtime.py`](../../backend/agent/runtime.py) | Enrollment, reconnect lifecycle |
| Transport and processor | [`transport.py`](../../backend/agent/transport.py), [`processor.py`](../../backend/agent/processor.py) | WebSocket I/O, message dispatch, heartbeats, acknowledgements |
| Command runner | [`commands.py`](../../backend/agent/commands.py) | Permissions, deadlines, concurrency, deduplication |
| Wire contract | [`agent/printers.py`](../../backend/agent/printers.py) and [`app/modules/printers/wire.py`](../../backend/app/modules/printers/wire.py) | Printer report schemas, kept in sync (a test checks parity) |
| Backend hub | `app/modules/agents/` | Identities, tokens, configuration, command queue |
| Redis | `AGENT_COMMS_URL` | Latest telemetry per agent, events, presence, commands and results |
| Agent SQLite | `.agent/cache.sqlite3` | Configuration and module state on the agent host |

## Command Flow

```mermaid
sequenceDiagram
    participant UI as Browser
    participant API as API process
    participant Redis
    participant Agent
    participant Printer

    UI->>API: Action (for example pause)
    API->>API: Check agent enabled, revision applied, action allowed
    API->>Redis: Queue command (id, expires_at)
    API->>Agent: command (topic, payload, expires_at)
    Agent-->>API: ack
    Agent->>Printer: Printer API call
    Agent->>API: command.result (succeeded / failed / unknown)
    API->>Redis: Store result
    API-->>UI: Result or live update
```

- Commands are marked `sent` before delivery and never resent automatically.
  At the deadline, queued commands become `expired` and unanswered ones
  `unknown`; check the printer before repeating.
- Retrying with the same id and content is safe; the same id with other
  content returns 409.
- Up to 100 pending results are sent again after a reconnect.

## Failure Behaviour

| Situation | Effect |
| --- | --- |
| Agent offline | Printers show offline; prints during the outage are not recorded |
| Redis down | No telemetry buffer and no command queue; there is no SQL fallback |
| Agent disabled | Access revoked, queued commands cancelled; running actions continue |
| Configuration invalid | `config.rejected`, previous configuration keeps running |

## Related Documents

- [Agents](../guide/agents.md): setup, settings, HTTP API, WebSocket v1 message table
- [Printers](../guide/printers.md): providers, live overview, operating printers
- [Print lifecycle](print-lifecycle.md): what the server does with the reports
- [Spool inventory and NFC](spool-inventory-and-nfc.md): the `nfc` module

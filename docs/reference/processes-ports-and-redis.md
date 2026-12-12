# Processes, Ports and Redis

[Documentation](../README.md) · [System overview](../architecture/system-overview.md) · [Settings](settings.md) · [Installation and operations](../operations/operations.md)

Which processes run, which connections they open and what they keep in
Redis/Valkey. Use it for firewall rules, reverse proxies and when sharing one
Redis between several installations.

```mermaid
flowchart LR
    browser["Browser"]
    proxy["Reverse proxy<br/>(optional, TLS)"]
    api["API process<br/>:8000 (API_PORT)"]
    worker["Worker"]
    beat["Beat"]
    redis[("Redis / Valkey<br/>:6379")]
    db[("Database")]
    agent["LAN agent"]
    printer["Printers"]
    station["Stations<br/>:80"]

    browser -->|"HTTPS, WebSocket"| proxy --> api
    agent -->|"HTTP(S), WebSocket<br/>/api/v1/agents"| api
    agent --> printer
    station -->|"HTTP(S) heartbeat, scans"| api
    api -->|"signed requests"| station
    api --> redis
    worker --> redis
    beat --> redis
    api --> db
    worker --> db
```

## Processes

| Process | Start | How many | Listens |
| --- | --- | --- | --- |
| API | `uvicorn app.main:app` (container role `api`) | Exactly one: holds agent and device connections and runs the background loops | `API_PORT` (default 8000) |
| Worker | `python -m app.workers.main` (role `worker`) | Any number | nothing |
| Beat | `python -m app.workers.beat` (role `beat`) | Exactly one | nothing |
| Migrate | `scripts/prestart.sh` (role `migrate`) | Once per update | nothing |
| Event monitor | `python -m app.workers.event_monitor` | Optional | nothing |
| Vite dev server | `bun run dev` in `frontend/` | Development only | 5173, proxies `/api` (including WebSocket) to `VITE_API_URL` |
| Agent | `modular-app-agent` | One per printer network | nothing (connects out) |

## Connections

| From | To | Protocol | Notes |
| --- | --- | --- | --- |
| Browser | API | HTTPS, WebSocket (`/api/v1/rpc/ws`) | Proxy must pass WebSocket upgrades |
| Agent | API | HTTP(S) and WebSocket under `/api/v1/agents` | Outbound only; message size limit equal on both sides (`AGENT_MAX_MESSAGE_BYTES`) |
| Agent | Printers | Moonraker, OctoPrint, PrusaLink as configured per printer | Inside the printer network |
| API | Printers | Same APIs, for printers without an agent | Direct reachability required |
| Station | API | HTTP(S) | Server URL set on the station |
| API | Station | HTTP, port 80 | Signed requests: setup, firmware update |
| API, worker | Redis/Valkey | Redis protocol, 6379 | URLs below |
| API | External systems | HTTPS | [Integrations](integrations/README.md); no redirects, no proxy from the environment |

## Redis / Valkey

Three URLs, each falling back to the previous one:

| Setting | Default | Used for |
| --- | --- | --- |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker (queues of jobs, webhooks, installations) |
| `WORKER_TRACKING_URL` | `CELERY_BROKER_URL` | Worker heartbeats, task tracking, app sessions, rate limits of external calls |
| `AGENT_COMMS_URL` | `WORKER_TRACKING_URL` | Agent messages and commands, printer dashboard updates, NFC scan list |

Keys use two prefixes, so several installations can share one database when
the prefixes differ:

| Prefix (default) | Keys | Lifetime |
| --- | --- | --- |
| `WORKER_TRACKING_PREFIX` (`modular-app:workers`) | `workers`, `tasks`, `task:<id>`, `events` (Pub/Sub), `app-sessions:<hash>`, `external:…` counters | `WORKER_RETENTION_SECONDS`, `WORKER_TASK_RETENTION_SECONDS`, counters by TTL |
| `AGENT_COMMS_PREFIX` (`modular-app:agents`) | `{<agent>}:lease`, `seen`, `records`, `index`, `commands`; `printer-dashboard:updates` (Pub/Sub); `nfc:scans` and `nfc:scans:updates` | Lease 70 s, messages `AGENT_COMMS_RETENTION_SECONDS`, scans last 50 for one day |

Redis holds no data that must survive a restore: agents reconnect, the
dashboard reloads from the database, lost scans and finished task records are
only history. The Celery queue does matter while jobs wait; keep its
persistence if queued jobs must survive a Redis restart. Outage effects:
[Outages runbook](../runbooks/outages.md#redis--valkey).

## Related Documents

- [System overview](../architecture/system-overview.md)
- [Settings](settings.md)
- [Containers and CI](../operations/containers-and-ci.md)

# System Overview

[Documentation](../README.md) · [Operations](../operations/operations.md) · [Settings](../reference/settings.md)

Modular App runs as one server (API, Celery worker, Celery Beat) with a SQL
database, Redis/Valkey and a blob store. Printers are reached through agents in
the printer LAN, spool stations report over HTTP, and external systems are
called by the API.

```mermaid
flowchart LR
    browser["Browser<br/>React app"]

    subgraph server["Modular App server"]
        api["API process<br/>FastAPI + background loops"]
        worker["Celery worker"]
        beat["Celery Beat<br/>one per deployment"]
    end

    db[("SQL database<br/>SQLite or PostgreSQL")]
    redis[("Redis / Valkey<br/>broker, tracking, agent messages")]
    blobs[("Blob store<br/>local or S3")]

    subgraph lan["Printer LAN"]
        agent["Agent"]
        printers["Printers<br/>Moonraker, OctoPrint, PrusaLink"]
        reader["NFC reader<br/>PC/SC"]
        station["ESP32 spool station"]
        cameras["Printer cameras"]
    end

    external["External systems<br/>Home Assistant, FilaMan / Spoolman,<br/>Paperless-ngx, NetBox, Wazuh, Forgejo,<br/>OIDC, SMTP, Pushover"]

    browser -->|"HTTP + WebSocket"| api
    api --> db
    api --> redis
    api --> blobs
    beat --> redis
    redis --> worker
    worker --> db
    agent -->|"WebSocket /ws, file transfers over HTTP"| api
    agent --> printers
    agent --> reader
    station -->|"HTTP, device token"| api
    api -.->|"signed HTTP requests"| station
    api -->|"snapshots, MJPEG"| cameras
    api -->|"HTTP clients"| external
```

## Overview

- The browser talks only to the API: REST through the generated client and a
  WebSocket for live printer updates.
- The API process owns the agent and device connections and runs the print-farm
  background loops. Run exactly one API process per deployment.
- Celery Beat only requests schedule checks; workers do the database work
  (jobs, schedules, installations).
- Agents connect out to the server, so the server needs no access to the
  printer network. Printers are never called directly by the server.
- Spool stations call the server with their device token; the server calls back
  with signed requests for NFC reads, writes and firmware updates.
- External systems are optional. A missing or failing integration never blocks
  request handling: calls have timeouts and report clear errors.

## Core Building Blocks

| Block | Role | Details |
| --- | --- | --- |
| API process | HTTP API, built frontend, agent and device hub, background loops (print tracking, production dispatch, automatic switch-off, offline watch, camera capture, asset reminders, maintenance reminders, usage retry, notifications) | [Starting processes](../operations/operations.md#starting-processes), [Events](../reference/events.md) |
| Celery worker and Beat | Jobs, schedules, webhooks, app installations | [Jobs and schedules](../guide/jobs.md) |
| SQL database | All domain data; SQLite for small setups, PostgreSQL for production | [Settings](../reference/settings.md#api-database-and-logs) |
| Redis / Valkey | Celery broker, worker tracking, agent message store | [Celery and monitoring](../reference/settings.md#celery-and-monitoring) |
| Blob store | Print files, media, images and documents (content-addressed) | [File storage](../reference/settings.md#file-storage) |
| Agent | Printer adapters, NFC reader, file transfers in the printer LAN | [Agents](../guide/agents.md) |
| Spool station | ESP32 with NFC, scale and display | [Devices](../guide/devices.md) |
| Integrations | One package per external system behind shared contracts (`backend/app/integrations/`) | [Settings reference](../reference/settings.md) |

## Communication Paths

| From → to | Transport | Authentication | Started by |
| --- | --- | --- | --- |
| Browser → API | HTTPS, WebSocket | JWT session (password or OIDC), API keys for scripts | Browser |
| Agent → API | WebSocket `/ws` (protocol v1), HTTP for file contents | Agent access token from enrollment | Agent |
| Agent → printer | Moonraker WebSocket/HTTP, OctoPrint and PrusaLink HTTP | Printer API keys from the agent configuration | Agent |
| Station → API | HTTP | Device token (`Authorization: Device …`) | Station |
| API → station | HTTP to the station's reported address | HMAC signature with the command key from pairing | API |
| API → camera | HTTP (snapshot, MJPEG) | Camera URL settings | API |
| API → external systems | HTTP (`request_json`: timeout, no redirects, no environment proxies) | Tokens from settings, stored encrypted | API |

## From Printer to Browser

```mermaid
sequenceDiagram
    participant P as Printer
    participant A as Agent
    participant API as API process
    participant DB as Database
    participant B as Browser

    P->>A: Status (push or poll)
    A->>API: telemetry over WebSocket
    API->>DB: Update print record and log
    API-->>B: Live update over WebSocket
    B->>API: Command (for example pause)
    API->>A: command with expiry
    A->>P: Printer API call
    A->>API: command.result
```

## Related Documents

- [Installation and operations](../operations/operations.md): processes, containers, updates
- [Agents](../guide/agents.md): enrollment, protocol, modules
- [Devices](../guide/devices.md): station pairing, signed requests, firmware updates
- [Events and lifecycle](../reference/events.md): domain events, startup and shutdown
- [Settings reference](../reference/settings.md): environment variables and the settings page

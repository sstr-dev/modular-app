# Events and Notifications

[Documentation](../README.md) · [System overview](system-overview.md) · [Events reference](../reference/events.md)

Modules publish domain events on an in-process event bus. Notifications,
event rules and plugins subscribe to it. Anything slow runs outside the
emitting operation: notifications in background tasks, webhooks as Celery jobs.

```mermaid
flowchart LR
    source["Emitting module<br/>print tracker, production,<br/>inventory, auth, ..."]
    bus["Event bus<br/>one per process"]
    dispatcher["Notification dispatcher<br/>(API process)"]
    channels["Email, Pushover,<br/>Home Assistant"]
    rules["Event rules<br/>conditions on event data"]
    jobs["Job in SQL"]
    worker["Celery worker"]
    webhook["Webhook (HTTPS)"]
    plugins["Plugin handlers<br/>context.events"]

    source -->|"emit"| bus
    bus --> dispatcher
    dispatcher -->|"background task"| channels
    bus --> rules
    rules -->|"match"| jobs
    jobs --> worker
    worker --> webhook
    bus --> plugins
```

## Overview

- The bus works inside **one process**: no Redis, no persistence, no replay.
  Emitting awaits the handlers, so handlers stay short.
- **Notifications** run in the API process, where print tracking emits. The
  selected events go to the selected channels; delivery happens in background
  tasks and failures are only logged.
- **Event rules** bind every registered domain event. A matching rule creates a
  job; the worker runs the handler (for example a webhook with retries and an
  `Idempotency-Key`). Rule failures never interrupt the emitting operation.
- **Plugins** subscribe through `context.events`; their subscriptions end when
  the plugin stops.

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Event bus | [`app/core/event_bus.py`](../../backend/app/core/event_bus.py) | Register, subscribe, emit with optional schema |
| Event registry | `app.core.domain_events` (`EVENTS`) | Names and payloads of domain events |
| Notification dispatcher | [`notifications/dispatcher.py`](../../backend/app/modules/notifications/dispatcher.py) | Selected events to channels |
| Channels | `notifications/channels.py` (`deliver()`) | Email, Pushover, Home Assistant notify |
| Event rules | [`jobs/events.py`](../../backend/app/modules/jobs/events.py) | Rule cache per process (changes apply within 5 seconds elsewhere), job creation |
| Worker | `app/workers/` | Executes jobs and webhooks |

## Related Documents

- [Events and lifecycle](../reference/events.md): all domain events and payloads, startup and shutdown
- [Notifications](../guide/notifications.md): channels and selectable events
- [Jobs and schedules](../guide/jobs.md#webhooks-and-event-rules): webhooks and event rules
- [Plugins](../development/plugins.md): subscribing from a plugin

# Events and process lifecycle

[Documentation](../README.md) · [Plugins](../development/plugins.md) · [Jobs](../guide/jobs.md)

## Using local events

The [EventBus](../../backend/app/core/event_bus.py) operates within **one process**.
It needs no Redis and is neither a persistent queue nor a deployment-wide bus.
Emission awaits handlers; long-running work belongs in jobs.

1. Declare a namespaced name using `register(name, schema=None)`.
2. Receive it with `subscribe(name, handler)`; the return value unsubscribes the handler.
3. Trigger it with `await emit(event, data, caller=None, callerobject=None)`.

Without a schema, `data` is a dictionary with string keys. An optional Pydantic
`BaseModel` validates the data; schema-based handlers receive a model. Registering
the same name with a different schema is rejected. Payloads are isolated per
recipient; handlers run in registration order. By default, a handler exception
stops further dispatch; `continue_on_error=True` continues after ordinary errors.
Cancellation is not swallowed.

Handlers receive `event`, `data`, and `caller`, optionally with the keyword
`callerobject`. `caller` is an optional string supplied by the emitter.
`callerobject` is an explicitly passed class/function/object reference, such as the
emitting instance; it is not inferred, copied, or serialized. Neither value is
**proof of authorization**.

Plugins use `context.events`: this scope removes its subscriptions on stop. Register
an event before subscribing. Explicitly arrange ordering for dependencies between
plugins; past events are not replayed. A handler must not trigger itself indefinitely.

## Existing domain events

| Event | Domain payload (in addition to `occurred_at`) |
| --- | --- |
| `auth.login_succeeded` | `user_id`, `method` |
| `apps.created` | `app_id` |
| `api_keys.created` | `api_key_id`, `user_id`; never the raw key |
| `users.updated` | `user_id`, `changed_fields`; no password values |
| `printers.print_started`, `printers.print_paused`, `printers.print_resumed`, `printers.print_completed`, `printers.print_failed`, `printers.print_cancelled` | `printer_id`, `printer_name`, `group`, `job_id`, `filename`, `state`, `message`, `progress`, `print_duration`, `filament_used_mm`. `print_failed` covers errors and `interrupted` prints |
| `production.dispatched`, `production.dispatch_failed`, `production.awaiting_confirmation`, `production.print_confirmed`, `production.part_completed`, `production.project_completed` | `project_id`, `project_name`, `part_id`, `part_name`, `printer_id`, `printer_name`, `dispatch_id`, `filename`, `good_qty`, `completed_qty`, `target_qty`, `error`, `actor` (see [Production](../guide/production.md)) |
| `printers.held`, `printers.released`, `printers.decommissioned`, `printers.recommissioned`, `printers.note_added`, `printers.command_sent`, `printers.material_changed`, `printers.powered_off`, `printers.offline`, `printers.maintenance_done` | `printer_id`, `printer_name`, `group`, `action`, `actor` (email), `note`. `powered_off`: [automatic switch-off](../guide/costs-energy.md#automatic-switch-off); `offline`: connection lost for five minutes while printing; `maintenance_done`: a [maintenance task](../guide/maintenance.md) was marked done (`note` = task name and note) |
| `printers.maintenance_due` | `printer_id`, `printer_name`, `group`, `task_id`, `task_name`, `hours_used`, `interval_hours`, `days_elapsed`, `interval_days`, `held` (printer was held by the task); once per due period, see [Maintenance](../guide/maintenance.md) |
| `printers.spool_low` | `printer_id`, `printer_name`, `group`, `provider`, `spool_id`, `spool_name`, `material`, `tool`, `remaining_g`, `threshold_g` (see [low stock](../guide/filaments.md#spool-inventory-spoolman-or-filaman)) |
| `assets.consumable_low`, `assets.license_expiring`, `assets.contract_notice_due`, `assets.contract_ending`, `assets.warranty_ending`, `assets.maintenance_due` | `subject_id` (consumable, license, contract or asset), `title`, `detail`, `due_date`. `maintenance_due`: `title` is the asset name, `detail` names the [maintenance task](../guide/maintenance.md) |
| `agents.config_updated`, `agents.command_sent`, `agents.data_received` | `agent_id`, `agent_type` and revision, command or message fields (see [Agents](../guide/agents.md#domain-events)) |

These events follow successful domain processing or commit. They are best-effort:
a handler failure cannot roll back a completed operation. A process crash before
job creation can lose the event. Mandatory atomic event persistence would require
an outbox, which is not implemented here. [Event rules](../guide/jobs.md) turn received events
into persistent executable jobs; [notifications](../guide/notifications.md) send selected
printer and production events by email, Pushover or Home Assistant.

All names and payload schemas are registered in
[core/domain_events.py](../../backend/app/core/domain_events.py) (`EVENTS`).

## Startup and shutdown

```mermaid
sequenceDiagram
    participant API as FastAPI lifespan
    participant DB as Database resources
    participant Manager as Plugin manager
    participant Bus as Local event bus
    participant Plugin as Enabled plugin
    API->>DB: Open session factory
    API->>Bus: Register domain and lifecycle events
    API->>Manager: Start and reconcile plugins
    Manager->>Plugin: start(context, config)
    Plugin->>Bus: Subscribe through context.events
    API->>Bus: Emit app.started
    Bus->>Plugin: Invoke subscribed startup handler
    Note over API,Plugin: Serve requests, reconcile plugin state periodically
    API->>Bus: Emit app.stopping
    Bus->>Plugin: Invoke subscribed shutdown handler
    API->>Manager: Close manager
    Manager->>Bus: Close plugin event scope
    Manager->>Plugin: stop()
    API->>DB: Release database resources
```

This shows normal FastAPI shutdown for one enabled plugin in one API process.
Only subscribed plugins receive lifecycle callbacks. Forced termination may skip
shutdown; the Celery lifecycle is described separately below.


| Lifecycle | Order / recipients |
| --- | --- |
| FastAPI startup | Create database resources and bus, declare events, start plugin manager, emit `app.started`, serve requests |
| FastAPI shutdown | Emit `app.stopping`, close subscriptions/plugins, release database resources |
| Plugin startup/shutdown | `start(context, config)` and `stop()` per API process; no additional global app startup/shutdown |
| Celery supervisor | Worker ready/shutdown signals map to `app.started`/`app.stopping` |
| Celery pool process | Initialization/shutdown with its own bus/loop instance |

Lifecycle payloads contain `application` (`fastapi`/`celery`), `process`
(`api`/`worker`/`pool`), and `pid`. `caller` is the application type; `callerobject`
is the FastAPI/Celery app. Ordinary handler failures do not prevent later lifecycle
handlers from running. A plugin enabled later does not receive a past `app.started`.

Worker integrations subscribe to `app.workers.celery_app.worker_lifecycle.bus`
before startup. API plugins are **not loaded automatically in Celery**. Worker
lifecycle handlers have their own persistent asyncio runner; task executions use
other loops. Do not share loop-bound clients/sessions across these contexts.
Pool startup hooks must remain short (Celery's startup limit is about four seconds).
Forced termination, crashes, or power loss can prevent shutdown hooks. The current
worker adapter does not emit separate `app.started`/`app.stopping` events for Beat
or the event monitor.

## Reference and monitoring

[Activity Bridge](../../backend/app/modules/plugins/examples/activity_bridge.py)
demonstrates subscriptions, datastore writes, and derived events. The separate
[Celery event monitor](../../backend/app/workers/README.md) processes technical broker
events. It is not this local bus and does not replace SQL job history.

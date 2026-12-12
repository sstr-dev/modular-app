# Jobs, event rules, and schedules

[Documentation](../README.md) · [Operations](../operations/operations.md) · [Plugin development](../development/plugins.md)

## Concepts and available job types

A **job** is a persistent request with status, configuration, attempts, and a result.
A **Celery task** executes it; tasks without job records are also possible. An
**event rule** creates jobs when local events match. A **schedule** creates jobs at
fixed intervals. **Beat** triggers schedule checks; workers execute those checks
and the jobs. SQL is authoritative for job status; Redis monitoring is short-lived.

| General handler | Purpose |
| --- | --- |
| `webhook` | HTTPS POST with JSON data |
| `maintenance.cleanup` | Delete old completed general jobs |

App installation/update/check/rollback still uses separate `ApplicationJob` records
with domain-specific locking. These operations are not registered general handlers.
Email tasks exist separately, but are not a general job type and are not registered
automatically by the current worker entrypoint. No Celery result backend is enabled.
Print-farm [notifications](notifications.md) and background loops (production
dispatch, automatic switch-off, usage retries) run in the API process, not as jobs.

## Using jobs

```mermaid
flowchart TD
    Manual["Superuser creates a job"] --> Persist["Persist job in SQL"]
    Event["Local domain event"] --> Rule{"Enabled rule matches?"}
    Rule -->|"Yes"| Persist
    Tick["Worker runs schedule-check task"] --> Due{"Enabled schedule due?"}
    Due -->|"Yes: claim schedule"| Active{"Existing pending or running job?"}
    Active -->|"Yes"| Advance["Advance next run only"]
    Active -->|"No"| Atomic["Commit job and next run together"]
    Atomic --> Publish["Publish job ID to Celery"]
    Persist --> Publish
    Publish --> Claim{"Worker claims pending job in SQL?"}
    Claim -->|"Yes"| Handler["Run registered handler"]
    Claim -->|"Already claimed or terminal"| Skip["No handler execution"]
    Handler --> Result{"Outcome"}
    Result -->|"Success"| Success["succeeded: store result"]
    Result -->|"Transient failure, attempts remain"| Retry["retrying: wait and republish"]
    Retry --> Claim
    Result -->|"Permanent failure or attempts exhausted"| Failed["failed: store safe error"]
```

Publication failures leave jobs pending. Manual jobs support redispatch; scheduled
jobs are republished on later ticks. The diagram shows normal execution: a worker
crash after claiming can leave a job running, as described under guarantees below.


Under **Administration → Jobs**, create a job, select its handler and configuration, and set
maximum attempts (1–10, default 3). The signed-in user is stored as actor.
Configuration/data must be JSON, at most 64 KiB combined. Click the job ID to open
details; handler results appear there when available.

Status progresses from `queued` to `running`, then `succeeded` or `failed`;
transient failures may enter `retrying`. Broker failures leave the request stored
and pending. **Redispatch job** republishes queued/retrying requests without
resetting attempts. It does not rerun completed jobs.

## Webhooks and event rules

The handler accepts `payload.config.url` and optional `payload.data`. The UI provides
URL and data fields. The URL must use HTTPS without embedded credentials or a
fragment. Redirects are not followed; proxy environment variables are ignored.
Internal HTTPS destinations are allowed for superusers; enforce network egress
restrictions outside the app if needed.

2xx means success. Network errors, 429, and 5xx receive bounded retries with
exponential delays (10–300 seconds). Other responses fail permanently. Timeout:
15 seconds of network inactivity. Response bodies are not downloaded.
`Idempotency-Key` contains the stable job ID. Recipients should use it to prevent
duplicate effects: a lost response can follow an already completed action.

Under **Event rules**, set a name, event, handler, configuration, and conditions.
Conditions compare top-level event data fields; all must match. An empty object
accepts every occurrence. Every registered domain event is bound (list in
[Events](../reference/events.md), `GET /jobs/events`); avoid rules on high-volume events such
as `agents.data_received`, which fires for every accepted agent message. The
webhook receives `event`, `data`, and `caller`; `callerobject` stays in the original
process. Changes/disabling affect future events, not existing jobs. Each API process
caches enabled rules: changes apply immediately in the process that saved them and
within 5 seconds in the others. A rule whose configuration no longer validates
(handler removed or its schema changed) is skipped and logged; other rules for the
same event still create jobs. Rule failures never interrupt the emitting operation
or later event handlers. Configurations are stored in SQL and readable by
superusers; do not put secrets in URLs.

## Schedules

Under **Schedules → New schedule**, choose a name, handler, interval in seconds,
and next run in local time. The minimum is 60 seconds, the maximum one year;
86400 seconds is a daily interval. These are fixed elapsed intervals, not calendar
or cron appointments; daylight-saving changes do not preserve a local daily clock
time. To operate them, [start Beat and a worker](../operations/operations.md#starting-processes).

**Pause/Resume** controls future runs. **Edit** changes configuration and timing.
**Delete** removes the schedule, not existing requests. **View job** opens the last
created job; cleanup may already have deleted it. Concurrent editing or an
intervening tick can produce 409: reload the current version and reapply changes.

Beat sends `app.jobs.scheduler_tick` every 30 seconds. A tick processes up to 100
due schedules. The next-run time and new job are committed atomically; concurrent
ticks cannot claim the same version twice. While a job for that schedule is
queued/running/retrying, no new job is created. Missed intervals coalesce into one
execution; the next due time is tick time plus interval.

After publication failure, up to 100 due pending scheduled jobs are republished
per tick, even after their schedule is deleted/paused. Duplicate messages are
possible; atomic SQL claims prevent concurrent execution of the same attempt.
Scheduled jobs use `schedule:<id>` as actor.

## Recurring cleanup

Create a schedule using `maintenance.cleanup`. Default configuration:

| Field | Default | Effect |
| --- | --- | --- |
| `succeeded_days` | 30 | Delete successful jobs older than this retention period |
| `failed_days` | 90 | Delete failed jobs older than this retention period |
| `batch_size` | 1000 | Maximum records deleted per run |

Retention periods allow 1–3650 days each; batch size allows 1–10000. Age is measured
from `finished_at`. Results contain `deleted_jobs` and `batch_limit_reached`. When
the limit is reached, more expired records may remain; subsequent runs process the
rest. Active/pending jobs, app installation history, audit logs, and datastore
contents are unaffected. No schedule is enabled automatically. Configuration belongs
to the job/schedule, not the environment.

## New handlers and worker tasks

Register a general job handler with `register(name, Handler(execute, config_schema))`
from [jobs.registry](../../backend/app/modules/jobs/registry.py).

1. Define a stable, unique name and a Pydantic configuration model.
2. Implement an async function receiving `payload` and `JobContext`. The context
   contains `id`, `attempt`, and `actor`. Own resources within the execution context;
   do not reuse sessions/clients from the API process.
3. Return `None` or a JSON dictionary of at most 64 KiB. Results are visible to
   superusers; exclude secrets. `RetryableJobError` signals a transient failure;
   other exceptions finish the job with a generic error message.
4. Load registration in **both API and worker** before accepting/executing requests.
   The current shared entrypoint loads built-ins through `jobs.service`. Importing
   a user plugin in the API process is insufficient. Do not start its API lifecycle
   just to import a handler; separate registration from live resources.
5. Use the returned unregister callback on unload. Do not remove handlers still
   needed by pending requests. Add tests for success, failure, retry, duplicate
   delivery, and resource cleanup.

For a standalone Celery task, add `register_tasks(application)` to the domain,
register a unique task name, and explicitly invoke registration from
`app/workers/celery_app.py`. References: [job adapter](../../backend/app/modules/jobs/tasks.py)
and [mail adapter](../../backend/app/modules/notifications/tasks.py). Keep domain
services independent of the Celery adapter. For async services, open and close
execution-owned database/loop resources. Publish after required database commits.
The schedule API calls only registered job handlers, not arbitrary Python functions
or task names from user input. Each new handler does not require another worker or
broker; changed worker code requires deployment/restart.

Declare additional local events in the bus first, then connect them to rules using
`app.state.job_rules.bind(event)` in the API; it returns a release function.
Install this binding in every API process. Plugins call
`context.bind_job_rules(event)` for an event they registered; the binding is
released when the plugin stops. Lifecycle events are deliberately not bound: each
API worker emits its own `app.started`, so one rule would create one job per worker.

## Guarantees and limitations

Job creation precedes broker publication. Manual jobs support redispatch; scheduled
jobs additionally support republication on ticks. Capturing domain events remains
best-effort, not a transactional outbox. External effects have no exactly-once
guarantee. If a worker dies after claiming a job, it may remain running; there is
no automatic lease recovery for uncertain effects. Check the external outcome
before creating another request.

Cleanup and result persistence use separate transactions: a crash may leave records
deleted without storing the count. Monitor events do not reconstruct these results.

## Management API

All paths below are under `/api/v1/jobs` and require an active superuser.

| Endpoint | Purpose |
| --- | --- |
| `GET/POST /` | List/create jobs |
| `GET /{id}`; `POST /{id}/dispatch` | Read status/result; republish a pending job |
| `GET /handlers`, `GET /events` | Available registrations |
| `GET/POST /rules`; `PUT/DELETE /rules/{id}` | Manage event rules |
| `GET/POST /schedules`; `PUT/DELETE /schedules/{id}` | Manage schedules |

Lists use `skip`/`limit`, at most 100. PUT replaces the object; schedule PUT also
requires `revision`. Job lists omit payloads but include results. The current
contract is available through OpenAPI at `/docs` in development/test.

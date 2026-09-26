# Worker registration and task attribution

## Identity and registration

Each worker application generates a new UUID when it starts. This identifies a worker
instance independently of its human-readable Celery hostname. A restart reusing the same
hostname gets a new UUID; completed task history still refers to the original instance.
Set `WORKER_NAME` to a distinct Celery hostname when running multiple workers on one host.
The default is `modular@%h`, with `%h` expanded by Celery.

A worker bootstep starts a heartbeat thread after the process pool is initialized.
The thread owns its synchronous Valkey client; it is not tied to a task's execution loop
or child process. Long-running tasks therefore do not stop supervisor heartbeats.
Registered metadata includes name, instance UUID, startup/last-seen times, concurrency,
active task count, loaded modules, supported task names, configured queues, execution
context and operator-supplied metadata. Task names are discovered from the actual Celery
registry after module registration; built-in Celery handlers are excluded.

## Valkey keepalive

| Setting | Default | Purpose |
| --- | --- | --- |
| `WORKER_REGISTRY_ENABLED` | `true` | Enable publishing and API discovery |
| `WORKER_METADATA` | `{}` | JSON object of public string labels per instance |
| `WORKER_CONTEXT` | `worker` | Execution context: worker, flask or fastapi |
| `WORKER_QUEUES` | `["celery"]` | Queues consumed by the worker entry point |
| `WORKER_REGISTRY_URL` | `redis://127.0.0.1:6379/3` | Independent presence store |
| `WORKER_REGISTRY_PREFIX` | `app.workers.v1` | Application namespace |
| `WORKER_HEARTBEAT_SECONDS` | `5` | Heartbeat interval |
| `WORKER_TTL_SECONDS` | `20` | Short presence lease |
| `WORKER_RETENTION_SECONDS` | `86400` | Recently offline metadata retention |

Use the same registry URL, prefix and enabled setting in producers and workers.
`WORKER_REGISTRY_ENABLED=false` skips the worker heartbeat bootstep and makes the API
return an empty list without querying Redis. Existing records expire normally.
`WORKER_METADATA` accepts labels such as environment, version, region or hardware;
do not include secrets because these labels are returned by the workers API.
For Compose, set per-instance labels in the worker service’s `environment.WORKER_METADATA`
(the supplied container label is `deployment=container`).

Redis stores `<prefix>:index` as a sorted set of instance UUIDs,
`<prefix>:record:<uuid>` as a JSON status record, and `<prefix>:lease:<uuid>` as
the expiring heartbeat. The record and API expose `task_types`, `queues`,
`execution_context` and `metadata` alongside identity and live state.
Queues describe startup configuration; change configuration and restart to update it.
A registered handler can process routed work only when its instance consumes the target
queue and has the required execution context. Presence is not a scheduling guarantee.

Each heartbeat atomically refreshes a short-lived lease and longer-lived metadata using
a Valkey transaction. Live state is `IDLE` or `BUSY`, based on the supervisor's observed
active requests. When the lease expires, the instance is excluded from the live worker
list; retained metadata and optional database snapshots remain separate. Graceful shutdown withdraws the lease
immediately. Process crashes or missed heartbeats become offline after TTL expiry.

Registry outages yield HTTP 503 and the frontend displays unknown presence; an unavailable
registry must not be mistaken for an empty worker list or proof that every worker died.
Workers log transport failures and retry on the next interval. Renewed heartbeats restore
live state automatically. Connection and I/O waits are bounded. Presence is independent
of `EVENTS_ENABLED` and the Celery result backend.

`GET /api/v1/workers?limit=100` defaults to IDLE/BUSY instances with valid leases, newest first, with a maximum
limit of 1000 active instances. Offline records do not consume the limit. HTTP and
WebSocket `workers.list` share this behavior. The worker panel refreshes with task history. Busy counts are sampled,
not instantaneous. A live heartbeat indicates the supervisor is alive, not guaranteed
broker readiness or the health of every child. Clock synchronization is expected for
metadata timestamps and retention indexing; Valkey lease expiry determines liveness.

## Which worker handled a task?

With `TASK_TRACKING_BACKEND=database`, migration **`0003_task_worker`** adds nullable `worker_id` and `worker_name` fields to
`task_records`. The bound Celery adapter passes the actual request hostname and its
application's worker-instance UUID to the execution service. The repository writes
both fields in the same conditional update that claims the task as STARTED.

Only the winning claimant is recorded. A duplicate delivery cannot overwrite assignment.
The fields remain on SUCCESS, FAILURE or CANCELLED records and appear in both individual
and paginated task API responses. The frontend task table shows worker name, instance
ID and the current presence of that instance when available.

Pending tasks are unassigned. Legacy records have unknown attribution; no historical
worker is invented. Retry creates a fresh unassigned task and retains the old attempt's
worker. Worker metadata can expire independently of task attribution. SQL attribution
persists; Redis attribution remains until the task record expires.
A worker absent from the active list is not automatically labelled offline in the task
table; it may be outside the result limit or metadata retention period.

This is **execution attribution**, not explicit worker selection. Celery chooses an
eligible consumer of the configured queue. The module/task names shown on registrations
expose supported handlers but do not implement custom capability-based routing.
API and worker module configuration must agree on task handlers.

Redis task tracking stores the same worker identity directly in each task record.
No SQL task write occurs in this mode. Its retention is controlled by
`TASK_TRACKING_TTL_SECONDS`, separately from worker leases and optional SQL snapshots.

## Failure boundaries

Expired presence never automatically fails, retries or reassigns tasks. A worker can lose
registry connectivity while still processing a task. Tasks left STARTED after a crash
require a deliberate reconciliation policy to avoid duplicated external side effects.
No database foreign key points into the ephemeral Valkey registry.

The container configuration uses `redis://valkey:6379/3` and the same namespace on API
and worker. Separate applications sharing Valkey should use distinct prefixes. See
[Valkey SET expiration](https://valkey.io/commands/set/) and
[Celery bootsteps](https://docs.celeryq.dev/en/stable/userguide/extending.html).

## Optional database snapshots

`WORKER_METADATA_PERSIST=false` is the default. Apply `./scripts/migrate.sh` to install
revision `0004_worker_records`, then set `WORKER_METADATA_PERSIST=true` on workers and
API and restart them. Keep `WORKER_REGISTRY_ENABLED=true` for worker publication.
The schema is always registered for migrations; disabling persistence never drops data.

A separate bounded background writer stores the latest snapshot per worker UUID in
`worker_records`: identity, timestamps, registered task names, queues, application
context, modules, concurrency, observed state, heartbeat/TTL settings and public labels.
Writes are best effort and coalesced when storage is slow. Database errors do not block
Valkey heartbeats or task execution. Abrupt shutdown may leave an older snapshot.
Snapshots remain until explicitly deleted by an operator; Valkey retention does not
remove SQL history. SQL state is a historical observation, never current presence.

`GET /api/v1/workers` remains the live Valkey list. Its `task_types` enumerate handlers
registered by that instance. `heartbeat_seconds` and `lease_ttl_seconds` expose configured
keepalive timing. Valkey lease expiry still determines offline status.
`GET /api/v1/workers/history?limit=100&offset=0` returns `enabled`, `snapshots`, `limit`
and `offset`; it returns an empty disabled response without database access when disabled.
Database failures return HTTP 503 rather than an empty history.

The frontend Workers section shows tasks, queues, context, modules, metadata and TTL.
Open **Saved worker metadata** to load stored snapshots separately from live registrations.
Use its refresh button to reload. The UI shows the 100 most recent stored instances;
the API supports pagination for older entries.

The optional `active_only` parameter defaults to `true`. Set
`GET /api/v1/workers?active_only=false` to include retained offline instances.
WebSocket `workers.list` accepts the same boolean in `params.active_only`.
Missing leases are reported as OFFLINE with zero active tasks. The limit applies after
filtering. The main UI keeps the active-only default; database history is separate.

## Different task sets per instance

Use `WORKER_TASKS` to allowlist registered application tasks per instance and
`WORKER_QUEUES` to select consumed queues. See the [two-worker routing example](worker-routing.md)
for the optional second worker, producer configuration and observable routing checks.

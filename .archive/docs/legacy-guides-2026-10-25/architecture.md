# Architecture

## Processes and transports

FastAPI owns async HTTP and WebSockets. Flask has an independent WSGI factory and
Jinja task manager; local development mounts it through a2wsgi at `/legacy`, while
Compose runs it as a separate process. FastAPI renders the modular Jinja frontend with Tailwind assets.
Nginx serves static assets and proxies page requests to FastAPI in containers. External agents connect over WebSockets.
Celery workers execute queued jobs in separate prefork processes.

```mermaid
flowchart LR
  Browser --> Nginx[Static frontend / reverse proxy]
  Nginx --> API[FastAPI HTTP and WebSocket]
  Nginx --> Flask[Flask and Jinja]
  Agent[External agent] --> API
  API --> Service[Application services]
  Flask --> Service
  Service --> Tracking[Selected task tracking]
  Tracking --> Redis[(Redis / Valkey DB 4)]
  Tracking -. optional .-> SQL[(SQLite / PostgreSQL)]
  Service --> Broker[(Celery broker DB 0)]
  Broker --> Worker[Celery worker]
  Worker --> Executor[TaskExecutor]
  Executor --> Tracking
  Executor --> Events[Pub/Sub DB 2]
  Events --> API
  Worker --> Presence[Worker leases DB 3]
  API --> Presence
  Worker -. optional metadata snapshots .-> SQL
```

## Resource ownership

`create_app()` imports configured module factories and registers API routes. The lifespan
owns its typed container, tracking client, SQL engine, event subscriber, connection manager
and worker registry. Constructing a SQL engine does not open a database connection.
Redis task tracking therefore needs no SQL task transactions. Other modules and optional
worker snapshots can still use SQL; the supplied bootstrap and Compose stack still run
schema migrations regardless of task tracking selection.

Flask request adapters use `task_service_scope`, creating and closing resources within
one async loop. Worker adapters similarly create tracking/event resources for each task.
Do not reuse async engines, Redis clients or sessions across event loops or pool children.
No repository keeps a global session. Agents use only transport contracts.

`WORKER_CONTEXT` selects plain, Flask or FastAPI context inside a dedicated Celery worker.
Flask creates an application context per task. FastAPI creates an application lifespan on
a separate loop per task; see [operations](../operations.md#task-submitters-and-execution-contexts)
for accessing its resources. HTTP servers do not embed queue consumers.

## Dispatch and tracking

HTTP and internal WebSocket adapters call services. WebSocket JSON-RPC validates named
input with Pydantic and invokes an explicitly registered in-app handler directly. It does
not synthesize HTTP requests or run HTTP dependencies. Shared authorization belongs in
services or connection/handler policy. [WebSockets](websockets.md) documents registration,
discovery, errors and notifications.

`TaskService` creates a tracking record before publishing through `CeleryDispatcher`.
`TaskExecutor` atomically claims it, records worker identity, executes domain logic and
conditionally completes it. Cancellation cannot be overwritten by late completion.
Retry creates a new record from retained input. The selected tracking store, not Celery's
result state, is authoritative for the task manager.

| Storage | Default purpose |
| --- | --- |
| Valkey DB 0 | Celery broker |
| Valkey DB 1 | Celery results, 24-hour expiration |
| Valkey DB 2 | Best-effort event Pub/Sub |
| Valkey DB 3 | Worker metadata and heartbeat leases |
| Valkey DB 4 | Task tracking, seven-day retention from creation |
| SQL | Navigation, application catalog/install state, optional task tracking and worker snapshots, module tables |

Redis uses optimistic transactions for state changes and sorted indexes for history.
SQL uses short session transactions. Backend selection is deployment-wide; switching
does not transfer records. [Celery](celery.md) explains retention and safe switching.

## Modules and dependency direction

Factories return `Module` descriptors for `api`, `flask`, `worker` and `metadata` roles.
Adapters call services, which use repositories and injected transport contracts. Task and installation routers delegate persistence to services; core navigation CRUD
owns short SQL transactions directly. Registration imports trusted configured packages; it does
not download plugins, hot-reload code, generate migrations or expose arbitrary functions.

`APP_MODULES` selects runtime capabilities. `SCHEMA_MODULES` retains schema ownership
independently. Core worker snapshot, menu and application catalog models are always registered. A module can register
Celery tasks without gaining task-manager endpoints automatically: those require explicit
payload/result contracts, services and adapters. See [module guide](adding-a-module.md).

## Failure boundaries

Tracking and broker publication are separate operations, even when they use the same
Valkey server. A crash between them can leave PENDING work; worker crashes can leave
STARTED records. There is no outbox, automatic reconciliation or exactly-once guarantee.
Cooperative cancellation does not undo external effects. Redis retention/eviction may
remove history; SQL history has no automatic expiry. Pub/Sub has no replay: reconnecting
clients refresh from the selected tracking store.

Worker leases report observed presence, not guaranteed scheduling readiness. Persisted
worker snapshots are historical observations, never a fallback for live liveness.
Authentication is disabled by default. With `AUTH_ENABLED=true`, shared user/role
permissions protect HTTP, RPC and task event delivery. See [authentication](auth.md).

## Frontend and installed applications

The core dashboard owns `/`; modules register additional Jinja pages. Navigation combines
module pages and SQL menu entries, with slash-separated groups for nested categories.
Application references resolve their current URL at request time. The menu editor owns
application configuration and installation controls; the optional workspace retains frames
while switching apps. A saved browser preference selects Auto, Dark or White appearance.

The application repository stores normalized catalog records and current/previous release
pointers in SQL. Files remain under `WEBAPPS_ROOT/releases`; downloads and extraction run
outside database transactions. A revision-checked transaction activates a prepared release.
See [Web apps](webapps.md) for migration, backups and operational limits.

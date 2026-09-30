# Settings reference

`src/app/config/settings.py` defines application configuration. Process environment
variables override `.env`, which overrides code defaults. `.env` is read relative to the
working directory; the shell scripts change into the repository root. Unknown keys are
ignored, so a misspelled variable does not necessarily fail startup. JSON arrays/objects
must use JSON syntax; do not source `.env` as a shell script.

Bootstrap creates `.env` from `.env.example` only if absent. Changing the example does not
update an existing `.env`. Restart affected local processes or recreate containers after
configuration changes. Tables below list **code defaults**, not every sample override.

## Container commands

| Variable | Code default | Meaning |
| --- | --- | --- |
| `CONTAINER_COMMAND` | `["docker"]` | Container engine executable and optional arguments |
| `COMPOSE_COMMAND` | `["docker","compose"]` | Compose executable and optional arguments |

The example configuration selects Podman: `CONTAINER_COMMAND=["podman"]` and
`COMPOSE_COMMAND=["podman-compose"]`. This invokes the installed provider directly,
avoiding the delegation notice from `podman compose`. Alternatively, set
`COMPOSE_COMMAND=["podman","compose"]` to let Podman select its Compose provider.
For Docker, use the code defaults above. These commands are configured independently.

`./scripts/container.sh` and `./scripts/compose.sh` forward arguments to the selected
commands. The local start/stop/status/logs scripts also use `COMPOSE_COMMAND`. Both
settings are nonempty JSON arrays, not shell command strings. Arguments retain their
boundaries; shell operators, variable expansion and command substitution are not evaluated.
Use trusted executable paths. Bootstrap must provide `.venv` before invoking wrappers.

```bash
./scripts/container.sh --version
./scripts/compose.sh version
./scripts/compose.sh -f compose.app.yml --profile routing up -d
./scripts/container.sh build --target worker -t modular-app-worker:local .
```

## HTTP and frontends

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_ENV` | `development` | Environment label |
| `API_HOST` | `127.0.0.1` | FastAPI bind address |
| `API_PORT` | `8000` | FastAPI port, 1–65535 |
| `SERVE_FRONTEND` | `true` | Render Jinja pages and serve frontend assets from FastAPI |
| `MOUNT_FLASK` | `true` | Mount Flask at `/legacy` in FastAPI |
| `FLASK_HOST` | `127.0.0.1` | Standalone Flask bind address |
| `FLASK_PORT` | `8001` | Standalone Flask port, 1–65535 |
| `FLASK_PROXY_PREFIX` | `false` | Trust one forwarded prefix header; enable behind the supplied proxy |

Flask settings also apply when constructing Flask contexts inside a worker. Changing
`API_PORT` requires a matching `AGENT_URL`. Container bind addresses are set by the images.

For `BRAND_NAME`, `BRAND_LOGO_TYPE`, `BRAND_LOGO`, `MENU_SORT` and `MENU_ORDER`, see the
[dashboard and branding guide](dashboard.md). Menu order saved in the editor takes
precedence over configuration defaults.

## Modules and SQL

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_MODULES` | `["app.modules.tasks.module", "app.modules.webapps.module", "app.modules.notes.module"]` | Installed runtime factories, loaded per process role |
| `SCHEMA_MODULES` | `["app.modules.tasks.module"]` | Persistent model inventory for migrations |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/app.db` | Async SQLAlchemy URL for SQL-backed features |
| `AUTO_MIGRATE` | `false` | Apply migrations from the local start script |

Runtime module removal does not remove schema ownership or queued messages. Core worker
snapshot metadata stays registered. API/worker entry points do not automatically migrate;
bootstrap and the Compose migration service explicitly run upgrades regardless of
`AUTO_MIGRATE`. See [module boundaries](modules.md) and [database setup](database.md).

## Task tracking and transports

| Variable | Default | Meaning |
| --- | --- | --- |
| `TASK_TRACKING_BACKEND` | `redis` | `redis` or `database` |
| `TASK_TRACKING_URL` | `redis://127.0.0.1:6379/4` | Redis/Valkey tracking connection |
| `TASK_TRACKING_PREFIX` | `app.tasks.v1` | Tracking namespace |
| `TASK_TRACKING_TTL_SECONDS` | `604800` | Redis retention from creation; at least 3600 seconds |
| `CELERY_BROKER_URL` | `redis://127.0.0.1:6379/0` | Celery job transport |
| `CELERY_RESULT_BACKEND` | `redis://127.0.0.1:6379/1` | Celery results, separate from application tracking |
| `TASK_ROUTES` | `{}` | Task-name-to-route mapping used by producers |
| `EVENTS_URL` | `redis://127.0.0.1:6379/2` | Worker/API event Pub/Sub |
| `EVENTS_ENABLED` | `true` | Enable shared event transport |

All producers and consumers must agree on tracking URL/prefix/backend. Backend changes
require draining old work; they do not copy history. Redis task TTL is independent of
Celery results and worker leases. `EVENTS_ENABLED=false` leaves polling available but
disables cross-process live events. SQL settings can still be needed by other modules.

## Worker execution and routing

| Variable | Default | Meaning |
| --- | --- | --- |
| `WORKER_NAME` | `modular@%h` | Celery name; `%h` expands to the hostname |
| `WORKER_CONCURRENCY` | `1` | Prefork execution processes per worker, 1–32 |
| `WORKER_CONTEXT` | `worker` | `worker`, `flask` or `fastapi` application context |
| `WORKER_QUEUES` | `["celery"]` | Queues consumed by this worker |
| `WORKER_TASKS` | Unset (`None`) | Optional exact allowlist of registered application task names |

The example file explicitly lists all four tasks for single-worker local development.
If `WORKER_TASKS` is omitted, every task registered by loaded modules remains available.
`[]` disables all application tasks. Names absent from registered modules fail startup.
Filtering happens **after registration**: it restricts the effective Celery task registry,
not Python imports. Built-in Celery handlers remain available.

`TASK_ROUTES` selects a queue when a producer publishes; `WORKER_QUEUES` selects consumers;
`WORKER_TASKS` selects handlers. None substitutes for the others. Configure unique worker
names and compatible queues/handlers. See the [two-worker example](worker-routing.md).
Flask/FastAPI contexts run inside separate Celery workers, not inside HTTP servers.

## Worker presence and optional history

| Variable | Default | Meaning |
| --- | --- | --- |
| `WORKER_REGISTRY_ENABLED` | `true` | Publish/read live worker registrations |
| `WORKER_REGISTRY_URL` | `redis://127.0.0.1:6379/3` | Presence connection |
| `WORKER_REGISTRY_PREFIX` | `app.workers.v1` | Presence namespace |
| `WORKER_METADATA` | `{}` | Public JSON object with string values |
| `WORKER_METADATA_PERSIST` | `false` | Best-effort SQL snapshots alongside Valkey presence |
| `WORKER_HEARTBEAT_SECONDS` | `5` | Refresh interval, at least 1 second |
| `WORKER_TTL_SECONDS` | `20` | Lease TTL, at least three heartbeat intervals |
| `WORKER_RETENTION_SECONDS` | `86400` | Metadata retention, at least 60 seconds and greater than lease TTL |

The example adds `environment=development` as a public metadata label. Do not put secrets
in labels. Enable snapshot persistence on workers and API after applying migrations.
It uses the presence bootstep, so workers also need `WORKER_REGISTRY_ENABLED=true`.
Disabling registry access returns an empty live list; unavailable enabled storage returns
an error instead. The API's `active_only` parameter is a request filter, not a setting.

## WebSockets and agents

| Variable | Default | Meaning |
| --- | --- | --- |
| `WEBSOCKET_MAX_BYTES` | `16384` | Incoming frame limit, at least 1024 bytes |
| `WEBSOCKET_SEND_TIMEOUT` | `5.0` | Positive per-send/lock timeout in seconds |
| `AGENT_URL` | `ws://127.0.0.1:8000/ws` | Legacy-protocol endpoint for the example agent |
| `AGENT_NAME` | `example-agent` | Agent identity label |
| `AGENT_HEARTBEAT_SECONDS` | `15.0` | Positive application heartbeat interval |
| `AGENT_BACKOFF_MAX` | `30.0` | Maximum reconnect delay, at least 1 second |

Use `/websocket` for JSON-RPC clients; the example agent uses `/ws` hello/ping envelopes.
See [WebSocket protocol](websockets.md) for message types and internal handlers.

## Compose inputs and overrides

Compose reads `.env` for interpolation, but only explicitly referenced variables reach
containers. It does not pass every application setting through automatically.

| Compose input | Default / requirement | Meaning |
| --- | --- | --- |
| `CONTAINER_DATABASE_URL` | `sqlite+aiosqlite:////app/data/app.db` | Container SQL URL; overrides container `DATABASE_URL` |
| `FRONTEND_PORT` | `8080` | Host port bound to loopback |
| `EXAMPLE_TASK_QUEUE` | `celery` | Queue route for `app.tasks.example` |
| `POSTGRES_USER` | `app` | PostgreSQL image user |
| `POSTGRES_PASSWORD` | Required | PostgreSQL password; sample value is development-only |
| `POSTGRES_DB` | `app` | PostgreSQL database |

The supplied application Compose file uses internal `valkey` URLs for broker, results,
events, presence and tracking. It interpolates tracking backend/prefix/TTL, presence
flags/prefix, module lists and the primary worker's concurrency/context/queues.
Names, task allowlists and labels are explicitly set per worker service. The primary
worker registers three tasks; the optional routing worker registers only reverse.
The shared `TASK_ROUTES` value always routes reverse to `routing-demo`; the local `.env`
`TASK_ROUTES={}` does not override that service definition. To customize these values,
edit the service environment or use a Compose override and recreate affected services.
The reverse task stays queued if no routing worker is running.

Frontend upstreams, agent endpoint, Flask proxy-prefix trust and image HTTP defaults
are also set for the container topology. Local `SERVE_FRONTEND`/`MOUNT_FLASK` entries do
not replace the API image defaults (`SERVE_FRONTEND=true`, `MOUNT_FLASK=false`). See [container operations](containers.md).


## Static web apps

`APP_MODULES` includes `app.modules.webapps.module` by default alongside the tasks and notes modules.
`WEBAPPS_ROOT` defaults to `./data/webapps` and contains immutable installed releases
and the previous release retained for rollback. Catalog configuration, install methods and
release metadata use `DATABASE_URL`, even when task tracking uses Redis. Compose sets it to
`/app/data/webapps` in the shared persistent data volume. Use a local filesystem with POSIX
file-lock support; Linux and macOS are supported. No extra Python dependency is required.
See [Web apps](webapps.md) for the operator import command and release installation API.

## Authentication and access control

See [Users, roles and authentication](auth.md) for `AUTH_ENABLED`, cookie/session settings,
`AUTH_ORIGIN`, `AGENT_API_KEY`, initial administrator setup and deployment behavior.
Authentication defaults to disabled; enabling it requires migration `0013_auth` and
an explicitly created administrator.

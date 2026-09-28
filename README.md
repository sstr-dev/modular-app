# Modular App

A modular Python application with FastAPI, Flask, Celery, Valkey, external WebSocket
agents, SQLAlchemy, Alembic and a Tailwind task manager. API, Flask, frontend and worker
can run as separate containers or as a compact local development stack.

See [Operations and module registration](docs/operations.md) for database ownership,
migrations, builds, startup, Flask/Jinja, and task execution contexts.

Configuration: [complete settings reference](docs/settings.md) and the commented
[.env.example](.env.example). Existing `.env` files are not updated by bootstrap.

Full [documentation index](docs/README.md), including
[release management](docs/releases.md).

Documentation starting points: [architecture](docs/architecture.md),
[declaring and using tasks](docs/celery.md#declare-a-celery-task-directly),
[adding a module](docs/adding-a-module.md), and
[partial Docker builds](docs/containers.md#partial-builds-and-targeted-replacement).

See the [shell script reference](docs/development.md#shell-script-reference) for setup,
start/stop, logs, restart and migration arguments.

## Local development

Requirements: Python **3.14+**, Git, Docker Compose v2 (or a compatible Podman provider),
and Linux for the process management scripts. Initial bootstrap downloads dependencies
from PyPI and the checksum-verified Tailwind CLI from GitHub; npm is not required.

```bash
./scripts/bootstrap.sh
source .venv/bin/activate
./scripts/start.sh
./scripts/status.sh
```

Open <http://127.0.0.1:8000/>. Bootstrap creates `.venv`, installs pinned dependencies,
creates `.env` only if absent, builds local CSS and runs `alembic upgrade head`.
Start launches Valkey, a worker, the API and an example agent. The API serves the
frontend and mounts Flask by default. `AUTO_MIGRATE=false` keeps startup migrations
explicit; enable it only when you intentionally want the development script to migrate.

Existing checkouts must run `./scripts/migrate.sh` before restarting after schema updates.
The current head is **`0010_menu_ordering`**; existing task history is retained.
For installations using the previous JSON app catalog, also follow the
[app catalog migration](docs/webapps.md#migrate-the-previous-json-catalog).

```bash
./scripts/migrate.sh
./scripts/restart.sh
./scripts/logs.sh worker
./scripts/stop.sh
```

Logs support `api`, `worker`, `agent`, `valkey`, or all Python processes with no argument.
Stop preserves databases and volumes. Optional PostgreSQL is managed separately.

## Dashboard and navigation

The start page `/` shows API status, active workers, recent tasks and application shortcuts.
It refreshes every 30 seconds while visible. Example forms are at `/tasks/examples`;
worker details and history are at `/tasks/workers` and `/tasks/history`.

Use `/settings/menu` to configure menu entries and applications, including installation,
updates, ZIP uploads and rollback. Apps are grouped as **Apps → Category → Entry**;
**Apps → Manager** opens the optional session workspace at `/webapps`.
Embedded views use the area below the navbar; ↗ opens them in a new tab. The navbar offers
Auto, Dark and White themes, saved per browser. See [Web apps](docs/webapps.md).

The menu editor's **Menu order** section lets you move groups, nested groups and pages
with arrow buttons. Choose manual or name sorting and click **Save order**. Preferences
are stored in the database and apply to all users and embedded pages immediately.

Navigation ordering is configured with `MENU_SORT=manual` (default) or `MENU_SORT=name`.
Name sorting ignores case and applies independently at every level, including groups and
built-in pages. Manual mode preserves module order and the editor's saved **Position**
values for custom links. `MENU_ORDER` is a JSON object of explicit priorities (lower first),
keyed by page path or full group name separated by ` / `. These priorities take precedence
in manual mode; unlisted nodes retain their existing order after listed nodes. Embedded
custom pages use their `/links/<id>` path; external links use their destination URL.
Restart the app after configuration changes. Name mode leaves manual priorities and saved
positions intact, so switching back restores them.

## Task manager and example tasks

Task tracking defaults to Redis/Valkey. Set `TASK_TRACKING_BACKEND=database` for SQL
tracking. All producers and workers must use the same backend; existing records are not
copied when switching. See [task tracking settings](docs/celery.md#selectable-task-tracking-and-addition-task).
The second example adds two numbers through the **Add numbers** form or
`POST /api/v1/tasks/add` (WebSocket method `tasks.add`).

The frontend lists tracked tasks with pagination, status filters, automatic refresh
and live WebSocket updates. Start an uppercase-message example with a duration from
0 to 60 seconds. Queued/running tasks can be cancelled; failed/cancelled tasks with
retained input can be retried as a **new task ID**, preserving the previous attempt.
Cancellation is cooperative and never kills a worker process. Tasks created before
migration 0002 have no retained input and therefore cannot be retried.

| Endpoint | Purpose |
| --- | --- |
| GET `/health` | Process liveness |
| GET `/api/v1/status` | Environment and loaded modules |
| GET `/api/v1/workers` | Worker registration, heartbeat state and supported tasks |
| GET `/api/v1/tasks?limit=20&offset=0&status=SUCCESS` | Task list and total count |
| POST `/api/v1/tasks/progress` | Sum of squares with optional percentage updates |
| POST `/api/v1/tasks/add` | Add two numbers; HTTP 202 |
| POST `/api/v1/tasks/example` | Create an example task; HTTP 202 |
| GET `/api/v1/tasks/{id}` | Read durable task status |
| POST `/api/v1/tasks/{id}/cancel` | Cooperatively cancel; HTTP 200 |
| POST `/api/v1/tasks/{id}/retry` | Create a new attempt; HTTP 202 |
| GET `/legacy/health` | Integrated or proxied Flask health |
| WS `/websocket` | JSON-RPC calls, discovery and notifications |
| WS `/ws` | Shared client/agent protocol |
| GET `/docs` | Swagger UI |

Unknown tasks return 404; incompatible controls return 409; invalid input returns 422.
Broker failures return 503 with the persisted task ID.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/example \
  -H 'Content-Type: application/json' \
  -d '{"message":"Hello worker","duration_seconds":5}'
```

See the [two-worker routing example](docs/worker-routing.md) for distinct task sets,
a dedicated reverse-text task and queue-isolation checks.

## Worker presence and attribution

Workers register in Valkey and renew a short heartbeat lease. The worker panel shows
only active IDLE/BUSY instances with valid leases, active task counts and last-seen times. Each task row shows
the worker that actually claimed it; attribution remains for the lifetime of the task
record (Redis retention applies, while SQL records have no automatic expiry).
Pending tasks are unassigned. See [worker registration](docs/workers.md) for keepalive
settings and the distinction between current presence and durable task history.

## Separate containers

```bash
cp -n .env.example .env  # only for a fresh checkout
# Reuse an existing .env if present.
./scripts/compose.sh -f compose.app.yml build
./scripts/compose.sh -f compose.app.yml up -d
```

Open <http://127.0.0.1:8080/>. The frontend container serves static files and proxies
HTTP/WebSocket requests to the API and `/legacy/` to Flask. API, worker, Flask, frontend,
agent and one-shot migration have individual Docker build targets. Runtime processes
run as non-root users. SQLite uses a shared named volume; no host database is copied
into an image. See [container deployment](docs/containers.md) for separate builds,
configuration, PostgreSQL, migration operations and shutdown.

## Dynamically loaded modules

Configure trusted Python module paths in `.env` as JSON arrays:

```dotenv
APP_MODULES=["app.modules.tasks.module"]
SCHEMA_MODULES=["app.modules.tasks.module"]
```

API and worker load `create_module(role)` on startup. Each role receives only its
router or worker hook. Invalid modules fail startup visibly. There is no hot reload or
loading from client input. `SCHEMA_MODULES` retains all schema-owning modules, including
those disabled at runtime, so Alembic does not mistake disabled features for removed tables.
See [modules](docs/modules.md) and [adding a module](docs/adding-a-module.md).

## Database

Default: `DATABASE_URL=sqlite+aiosqlite:///./data/app.db`. SQLAlchemy async sessions and
repositories manage explicit transactions. Only Alembic changes the runtime schema.
`TaskRecord` stores identity, lifecycle, timestamps, input, result and sanitized errors.

```bash
alembic upgrade head
alembic current
alembic history
alembic revision --autogenerate -m "add example"
# Review the generated migration before applying it.
alembic downgrade -1
```

PostgreSQL is available through asyncpg and an optional Compose profile:

```bash
./scripts/compose.sh --profile postgres up -d postgres
# DATABASE_URL=postgresql+asyncpg://app:local-development@127.0.0.1:5432/app
./scripts/migrate.sh
./scripts/restart.sh
```

Switching URLs does not copy SQLite data. See [database architecture](docs/database.md).

## Quality and documentation

```bash
ruff check .
ruff format --check .
pytest
mypy src
python scripts/smoke.py  # requires the running local stack
```

Dependencies are pinned in `requirements-dev.lock`. Tailwind release URLs and SHA-256
digests are pinned in `scripts/tailwind-lock.json`. Rebuild CSS with
`python scripts/frontend.py`; generated CSS is included in the repository.

- [Architecture](docs/architecture.md), [modules](docs/modules.md), [events](docs/events.md)
- [Worker registration](docs/workers.md), [task lifecycle](docs/celery.md), [WebSockets](docs/websockets.md), [agents](docs/agents.md)
- [Development](docs/development.md), [dependency upgrades](docs/development.md#upgrade-python-dependencies), [Tailwind upgrades](docs/development.md#upgrade-tailwind-css), [coding standards](docs/coding-standards.md)
- [Containers](docs/containers.md), [manual checks](docs/development.md#manual-checks)

This is a local development bootstrap. Authentication, authorization, a transactional
outbox and crash reconciliation remain explicit extension points, not hidden guarantees.

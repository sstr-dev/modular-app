# Operations and module registration

## Components and database tables

The backend owns database models and operations; frontends consume APIs. Runtime
namespace/key storage and arbitrary client-created SQL tables are not provided.

Each trusted Python module exports `create_module(role)` and returns a `Module`:

- `name`: unique component identifier.
- `models`: SQLAlchemy model classes inheriting the shared `Base`, declared in every role.
- `requires`: names of other configured modules required by this component.
- `router`: optional FastAPI router for the `api` role.
- `blueprint`: optional Flask blueprint for the `flask` role.
- `register_worker`: Celery registration hook for the `worker` role.
- `metadata`: schema discovery role, without HTTP or worker registration.

Configure `APP_MODULES` as a JSON array of import paths, for example
`["app.modules.tasks.module", "app.modules.printers.module"]`. Modules are imported at
process startup, not hot-reloaded. Missing dependencies, duplicate modules and duplicate
table registrations fail startup. `requires` validates presence, not initialization order;
module factories must not rely on another factory having run.

`DatabaseRegistry` owns the selected model mappings and copied migration metadata.
`lookup("task_records")` resolves an explicitly registered model. Table keys include the
schema when specified. Unregistered foreign-key targets fail registration. Models merely
imported into global metadata are not implicitly part of the schema.

FastAPI exposes registries as `app.state.modules` and `app.state.database_registry`;
Flask uses `current_app.extensions["modules"]` and `["database_registry"]`.
These are internal service registries, not unrestricted database HTTP endpoints.
Use module services and repositories for transactions, validation and authorized access.
The existing task module demonstrates model, route, blueprint and worker registration.

## Database changes and migrations

Use `DATABASE_URL=sqlite+aiosqlite:///./data/app.db` locally or
`postgresql+asyncpg://USER:PASSWORD@HOST:5432/DB` for PostgreSQL. Each async `Database`
instance and its sessions belong to one event loop. `database.transaction()` commits
on success and rolls back on errors. Never share sessions between tasks or threads.

Keep `SCHEMA_MODULES` as the complete persistent schema inventory even when disabling a
runtime module in `APP_MODULES`. Removing a schema module can generate destructive drops.
No application startup creates or alters tables automatically.

To add or change a table:

1. Define the model on `app.core.database.base.Base` and add it to `Module.models`.
2. Add its module to `SCHEMA_MODULES` and, when needed, `APP_MODULES`.
3. Activate the virtual environment and create a migration:
   `alembic revision --autogenerate -m "Add printer records"`.
4. Review upgrade and downgrade operations, especially inferred drops or renames.
   Add explicit data migration operations when a column change needs them.
5. Back up persistent data and apply with `./scripts/migrate.sh` or `alembic upgrade head`.
6. Restart application processes. Deploy migrations once before producers and workers.

Use `alembic current` and `alembic history` for inspection. A reviewed, reversible
migration can be undone with `alembic downgrade -1`; backups remain necessary for
removed data. Existing revisions must not be rewritten after deployment. Inspect individual
changes in the [migration files](../migrations/versions/).

## Transfer between PostgreSQL and SQLite

Run `.venv/bin/python scripts/transfer_database.py --source SOURCE_URL --target TARGET_URL`
from the project root. Ordinary `sqlite:///...` and `postgresql://...` URLs and their
async-driver forms are accepted. Alternatively, provide `SOURCE_DATABASE_URL` and
`TARGET_DATABASE_URL` through the environment to keep credentials out of command arguments.
If neither `--target` nor `TARGET_DATABASE_URL` is supplied, the target is read from
`Settings().database_url` (`DATABASE_URL` / `.env`). An explicit `--target` takes precedence.
`--batch-size` controls rows per batch (default 500, maximum 1000).

The source must already be at this checkout's Alembic head. In the default full-transfer mode,
the target PostgreSQL database
must exist and contain no tables; a target SQLite file and its parent directory are created
when needed. In full-transfer mode, existing target tables are refused, including empty application tables.
The script creates the target schema and copies all registered core/module tables plus the
Alembic revision in foreign-key order. Keep `SCHEMA_MODULES` complete; unknown tables,
missing columns and views cause a refusal. Custom SQL schemas are unsupported.

### Import into an Alembic-prepared target

Configure the target in `DATABASE_URL`, run `./scripts/migrate.sh upgrade head` against it,
then run `.venv/bin/python scripts/transfer_database.py --source SOURCE_URL --data-only`.
Both databases must match the registered schema and be at Alembic head. This mode preserves
target tables and the Alembic revision and inserts only application data.

The default requires all application tables to be empty. Since Alembic creates seed data,
a freshly migrated target normally needs the additional **`--replace-data`** flag. This
explicitly deletes **all existing target application rows**, including seed data, before
copying the source. It is a replacement, not a merge; take a backup if the target has useful
data. Deletion and import run in one transaction; failure restores the previous target rows.
`--replace-data` is only accepted together with `--data-only`. PostgreSQL target tables are
locked during the import; keep application processes stopped throughout the cutover.

The transfer reads a consistent source snapshot, preserves UUIDs, JSON, SQL/JSON nulls,
booleans and timestamps, checks row counts, and advances PostgreSQL primary-key sequences.
Timezone-aware SQLite timestamps are interpreted as UTC, matching application storage.
All target schema/data changes commit together; failures roll back the transfer. A newly
created SQLite file/directory may remain empty after failure. The source is read-only.

Stop application writers before the final transfer so later changes are not missed. After
success, change `DATABASE_URL` and restart the application. This copies database contents
only: installed webapp files, Redis/Valkey data and external resources are not transferred.
Neither the application's configuration nor the source database is modified by the script.

For integration tests, set `TEST_TRANSFER_POSTGRES_URL` to an **empty disposable** PostgreSQL
database and run `pytest tests/test_database_transfer.py`. The test creates application
schema and test data there; do not point it at an application database.

## Task tracking backend

`TASK_TRACKING_BACKEND=redis` is the default and avoids SQL for task operations.
Set `TASK_TRACKING_BACKEND=database` to use SQL instead. Configure the same backend on
all producers and workers, drain pending work before switching, and restart together.
See [tracking configuration](celery.md#selectable-task-tracking-and-addition-task) for
Redis URL, namespace, TTL and the second example task (`app.tasks.add`).

## Task submitters and execution contexts

FastAPI, Flask and worker code can all submit jobs. Execution uses dedicated Celery
processes; selecting a Flask or FastAPI context does not start a queue consumer inside
an HTTP server. Run the same installed application code in each producer and consumer.

FastAPI provides `/api/v1/tasks` and `/api/v1/tasks/example`, plus get, cancel and retry
routes. Standalone Flask exposes the same task routes. When mounted or proxied, its routes
start with `/legacy/api/v1/tasks`. The JSON payload for the example contains `message`
and `duration_seconds`; it produces an uppercase message and records its actual worker.

Worker code and other adapters can use `task_service_scope(settings)` from
`app.tasks.services`: enter it using `async with`, then `await service.create(payload)`.
A synchronous Celery body can run that coroutine with `asyncio.run`. This scope owns and
closes its own selected tracking, publisher and event resources. Do not wait for a child task's
result inside a worker task; use Celery chains or callbacks for dependent jobs.

Select the execution context with `WORKER_CONTEXT`:

| Value | Task environment |
| --- | --- |
| `worker` | Default plain Celery execution |
| `flask` | A fresh Flask app context for each task; `current_app` and module extensions are available |
| `fastapi` | A fresh FastAPI application and lifespan for each task; access through `current_fastapi_app()` |

Flask provides an application context, not a request context. FastAPI has no implicit
HTTP request or `Depends` resolution inside Celery. Its lifespan runs on a separate loop;
submit coroutine work that uses `app.state.container` with
`asyncio.run_coroutine_threadsafe(coroutine, app.state.task_loop).result()` from the task
body. Do not use that container's async database on a new loop. Independent work may
instead use `task_service_scope`. Application startup/shutdown runs per task, so select
these contexts only for tasks needing application services. Registered tasks inherit the
contextual task base; a module that supplies its own Celery task base must preserve it.

Route specific tasks to dedicated queues. All producers must use the same `TASK_ROUTES`,
for example `{"app.tasks.example":{"queue":"flask-jobs"}}`. Start its consumer with:

```bash
WORKER_CONTEXT=flask WORKER_QUEUES='["flask-jobs"]' WORKER_NAME='flask@%h' python -m app.workers.main
WORKER_CONTEXT=fastapi WORKER_QUEUES='["api-jobs"]' WORKER_NAME='fastapi@%h' python -m app.workers.main
WORKER_CONTEXT=worker WORKER_QUEUES='["celery"]' WORKER_NAME='plain@%h' python -m app.workers.main
```

Use different task-name routes for each queue. Unrouted tasks use `celery`. Do not attach
workers with different contexts to the same queue when tasks require a particular context.
Queue selection determines the compatible consumer pool; the selected tracking store records the actual
worker ID and name when that worker claims the task. Configure unique worker names.
The supported worker entry point explicitly uses the prefork pool.

## Flask frontend

Flask serves `flask_app/templates/tasks.html` using **Jinja**, Flask's template engine.
Open `/legacy/` in the integrated application or container frontend, or `/` on standalone
Flask. The task manager lists history and worker assignments and provides submission,
cancellation, retry, pagination and manual refresh. Operations call Flask's JSON API.
HTML values are autoescaped and JavaScript displays error messages as text.

Add module pages using `Module.blueprint`; supply blueprint template folders for module
owned templates. Include those templates in package data when building wheels.
`FLASK_PROXY_PREFIX=true` trusts one proxy's `X-Forwarded-Prefix` header and is enabled
only on the internal Compose Flask service. Leave it false for direct public access.
The included Nginx proxy sets `/legacy` so generated links retain the prefix.

## Build and start

Local initial setup: `./scripts/bootstrap.sh`, then `./scripts/start.sh`.
Bootstrap installs the locked dependencies, builds frontend CSS and applies migrations.
For an existing checkout, activate `.venv`, run `./scripts/migrate.sh`, then
`./scripts/restart.sh`. Local main frontend: `http://127.0.0.1:8000/`;
Flask/Jinja frontend: `http://127.0.0.1:8000/legacy/`.

Start standalone Flask with `python -m app.flask_app.main` (default port 8001).
It needs matching tracking, broker and module configuration; SQL-using features also
require the configured database and schema migrations.
The task-context workers above use those same settings.

Build Python artifacts with `python -m pip wheel --no-deps --wheel-dir dist .`.
Build CSS separately with `python scripts/frontend.py` when changing the Tailwind
frontend. Flask's Jinja template is packaged in the Python wheel and needs no CSS build.

For containers:

```bash
./scripts/compose.sh -f compose.app.yml build
./scripts/compose.sh -f compose.app.yml up -d
./scripts/compose.sh -f compose.app.yml logs -f api worker flask
```

The migration service runs before API, worker and Flask. Their SQLite volume is shared;
Valkey carries broker, events and worker leases. Open `http://127.0.0.1:8080/` or
`http://127.0.0.1:8080/legacy/`. For the example task, Compose accepts
`EXAMPLE_TASK_QUEUE=flask-jobs`, `WORKER_QUEUES='["flask-jobs"]'` and
`WORKER_CONTEXT=flask`. Add worker services using the same worker image for simultaneous
context-specific consumers; override `TASK_ROUTES` in every producer service for more
module tasks. Docker image targets remain independently buildable: `api`, `flask`,
`worker`, `frontend`, `migrate`, and `agent`.

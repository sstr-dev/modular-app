# Database and persistence

This page describes SQL-backed features. Task tracking defaults to Redis/Valkey; select
`TASK_TRACKING_BACKEND=database` to use the SQL task lifecycle below.

## SQLAlchemy architecture

`Base` uses `DeclarativeBase` and deterministic constraint naming. `Database` owns a
`create_async_engine()` and `async_sessionmaker(expire_on_commit=False)`. Models use
SQLAlchemy 2.x `Mapped` and `mapped_column`. Repositories use typed query APIs, never
SQL string construction from user input. HTTP responses use separate Pydantic schemas.

`TaskRecord` contains UUID `id`, unique `celery_task_id`, `task_type`, `status`, UTC
`created_at`/`updated_at`, JSON `payload`, JSON `result`, a sanitized `error` string, and nullable `worker_id`/`worker_name` attribution.
Input is retained for retries; large files and secrets must not be placed in payloads.
`can_cancel` and `can_retry` are derived response fields, not persisted columns.

## Sessions and transaction ownership

```python
async with database.transaction() as session:
    record = await TaskRepository(session).get(task_id)
```

`async_sessionmaker.begin()` commits on success, rolls back on exceptions or cancellation,
and closes the session. Repositories may flush but never commit independently. The service
owns transaction boundaries. Even reads have explicit session lifetimes.

FastAPI: request → injected service → open session → repository → commit/rollback →
close session → response. Creating a task commits before broker publishing, then reads
current state through a new transaction. Broker waits never hold a database transaction.

Celery: task → private async loop and engine → claim transaction → domain work → result
transaction → close sessions → dispose engine. No session crosses process boundaries,
and asyncpg pools are not reused between different event loops. A future persistent
worker loop could reduce engine setup costs without changing repository contracts.
Agents communicate exclusively through APIs/WebSockets.

Cancellation uses a conditional update from PENDING/STARTED/RETRY. Worker completion
requires STARTED, so a cancellation committed first cannot be overwritten by late success.
Retry creates a new record with retained input rather than resetting the previous attempt.

## SQLite development

Default URL: `sqlite+aiosqlite:///./data/app.db`. Scripts run from the repository root;
relative paths resolve there. Bootstrap and Alembic create parent directories. Application
startup never creates tables. `data/` is ignored by Git and excluded from image builds.

Every connection enables foreign keys and a 5000 ms busy timeout. SQLite still supports
one writer at a time; async I/O does not change that. Transactions remain short and worker
concurrency defaults to one. SQLite is intended for local development and does not provide
PostgreSQL's concurrency characteristics.

SQLite drops timezone offsets from timestamp values. Writes use UTC and response schemas
normalize naive returned values to UTC. This is isolated to serialization, not domain logic.

## PostgreSQL configuration

asyncpg is installed. Configure `.env`, start the optional infrastructure profile and migrate:

```bash
./scripts/compose.sh --profile postgres up -d postgres
# DATABASE_URL=postgresql+asyncpg://app:local-development@127.0.0.1:5432/app
./scripts/migrate.sh
./scripts/restart.sh
```

Set `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` consistently. Password characters
in URLs need percent-encoding. All API/worker/migration processes must use the same URL.
The same generic UUID, JSON, string and timestamp types support both dialects. Changing
the URL does not copy data from SQLite. See [containers](containers.md) for internal
container DNS and `CONTAINER_DATABASE_URL`.

## Alembic and dynamic model registration

`migrations/env.py` reads the central `Settings`, calls `registered_metadata()` and executes
synchronous Alembic operations through `connection.run_sync()` on an async engine. SQLite
batch rendering is enabled; offline SQL uses the same configured URL. No duplicate URL
is stored in `alembic.ini`.

Alembic loads `SCHEMA_MODULES` in the metadata role before inspecting the explicitly registered tables copied into migration metadata.
Each module factory declares its model classes and they must use the shared `Base`.
The core `WorkerRecord` is always included, independently of runtime module/persistence
settings. Additional models imported into `Base.metadata` are not implicitly registered.
Keep disabled runtime modules in the schema list to prevent accidental drop suggestions.
Schema changes occur only through migrations; `create_all()` is restricted to isolated tests.

Migration history:

| Revision | Change |
| --- | --- |
| `0001_task_records` | Initial table, unique Celery ID and status index |
| `0002_task_payload` | Nullable retained input for retries |
| `0003_task_worker` | Actual claiming worker UUID/name |
| `0004_worker_records` | Optional worker metadata snapshots |
| `0005_task_progress` | Nullable task percentage |
| `0006_menu_links` | Persistent custom navigation |
| `0007_menu_icons` | Symbols and icon-only presentation |
| `0008_application_catalog` | SQL app catalog, install state and menu references |
| `0009_application_menu` | Initial app menu entries; current head |

Migration 0002 preserves legacy rows with `payload=NULL` because their original input
cannot be reconstructed reliably. They remain readable but cannot be retried. Downgrading
0002 discards retained inputs; downgrading 0001 destroys task history.

## Schema change workflow

1. Change the model and declare it in the module descriptor.
2. Ensure its import path is in `SCHEMA_MODULES`.
3. Generate a migration.
4. Review columns, nullability, defaults, constraints, indexes, data loss and both dialects.
5. Apply the reviewed migration. Run validation commands separately when requested.

```bash
alembic revision --autogenerate -m "add agent table"
# Always review generated operations before proceeding.
alembic upgrade head
alembic current
alembic history
```

Optional manual validation: `pytest` and `alembic check`. A deliberate rollback uses
`alembic downgrade -1` only after reviewing its data loss and taking backups; it is not
a normal upgrade step.

Never rewrite a migration already used in shared environments. Add a new revision.
`./scripts/migrate.sh` defaults to `upgrade head` and accepts other Alembic arguments.
Only the development script's explicit `AUTO_MIGRATE=true` and the container one-shot
migration service automate upgrades. Imports and API/worker entry points never migrate.

## Tests and deployment considerations

Tests use temporary SQLite databases. Migration tests check empty-database upgrade,
metadata parity, downgrade/upgrade and preservation of legacy records. Repository tests
cover transactions, cancellation rollback and conditional state transitions.

For production use PostgreSQL, tuned pools/timeouts, secret management, TLS, backups with
restore checks, serialized migrations and monitoring for stuck states. Durable dispatch
requires an outbox; worker crashes require an explicit reconciliation/idempotency policy.

Worker attribution is assigned atomically with STARTED and preserved after completion.
Existing rows remain unassigned. Live worker presence is stored independently in Valkey,
so registry retention or outages never remove task history or alter task status.
See [workers](workers.md) for registration and TTL semantics.

## Optional SQL task tracking

Task tracking now defaults to Redis/Valkey. Select `TASK_TRACKING_BACKEND=database`
to use the SQL task repository described above. Schema registration remains stable when
Redis is selected, so switching does not drop SQL history. See [Celery and task tracking](celery.md)
for retention, backend switching and the addition example.

## Navigation and application catalog

Navigation and webapp installation state use SQL even when task tracking uses Valkey.
`menu_links.application_id` optionally references `applications`; custom URL links remain
supported. Application records store the install method, configuration, release metadata
and active/previous generation pointers. Actual app files live under `WEBAPPS_ROOT`.

Migrations `0006`–`0009` add menu entries, symbols, the normalized app catalog and initial
app navigation. Run `./scripts/migrate.sh upgrade head`; existing JSON catalogs additionally
need the [catalog import command](webapps.md#migrate-the-previous-json-catalog). Back up SQL
and release files together with writes stopped.

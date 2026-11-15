# FastAPI Backend

[Central handbook](../docs/README.md) · [Installation and operations](../docs/operations.md) ·
[Settings and effects](../docs/settings.md) · [Plugins](../docs/plugins.md) ·
[Jobs and scheduler](../docs/jobs.md) · [Events/Lifecycle](../docs/events.md)

This page supplements the handbook with backend scripts and technical details.
Settings defaults and current process workflows are maintained centrally in the handbook.

## Requirements and configuration

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). Run backend commands from
`backend/`; the workspace virtual environment is `.venv/` at the repository root.

Settings read the repository-root `.env`, with process environment variables taking
precedence. `app/core/config.py` owns `AppSettings`, `DatabaseSettings` and the common
`ModuleSettings` base. Domain-specific settings live in `app/modules/<domain>/config.py`.
Settings getters cache their values within each process.

Configure `PROJECT_NAME`, `DATABASE_URL` and an appropriate `FASTAPI_ENV`.
`DEBUG` accepts boolean values. Authentication needs a non-default `SECRET_KEY`.
Database URLs support PostgreSQL through psycopg and SQLite through aiosqlite;
settings normalize supported plain PostgreSQL/SQLite URLs to their async drivers.

## Local development

Install dependencies, apply migrations, initialize the administrator and start FastAPI:

```console
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.initial_data
uv run --locked uvicorn app.main:app --reload
```

Configure a reachable PostgreSQL instance or a SQLite file before preparing the
database. Administrator settings are described below. The API defaults to
`http://localhost:8000/api/v1`; `/utils/health-check/` under that prefix reports
application liveness, without checking database or mail availability.

`/docs`, `/redoc` and `/api/v1/openapi.json` are enabled only when `FASTAPI_ENV` is
`development` or `test`. The private user-creation route is registered only in
`development`.

## Backend scripts

Run these scripts from `backend/` using `uv run --locked bash scripts/<name>.sh`.

| Script | Purpose |
| --- | --- |
| [`prestart.sh`](scripts/prestart.sh) | Applies `alembic upgrade head`, then runs `python app/initial_data.py` to initialize the administrator. Requires database access and bootstrap settings. |
| [`lint.sh`](scripts/lint.sh) | Runs Mypy, ty, Ruff lint checks and Ruff's formatting check against `app/`. Does not apply fixes. |
| [`format.sh`](scripts/format.sh) | Applies Ruff lint fixes and formatting to `app/` and `scripts/`. Modifies files. |
| [`test.sh`](scripts/test.sh) | Runs `tests/` through Pytest and Coverage with `FASTAPI_ENV=development`, prints coverage and writes `htmlcov/`. |
| [`tests-start.sh`](scripts/tests-start.sh) | Calls `test.sh` and forwards its arguments. Arguments currently set the HTML coverage title; they are not passed to Pytest. |

`prestart.sh` combines migration and initial-user setup for deployment startup.
The separate commands in Local development expose the same preparation steps.
Scripts stop when a command fails.

## Backend structure

- `app/main.py`: application factory, logging, CORS, lifespan and optional frontend.
- `app/api/main.py`: domain-router registration and environment-specific routes.
- `app/api/routes/`: healthcheck and development-only private adapter.
- `app/core/`: configuration, database resources, dependencies, security and shared bases.
- `app/modules/<domain>/`: routers, Pydantic schemas, ORM models and business services.
- `app/modules/registry.py`: explicit loading of domains with ORM tables.
- `app/initial_data.py`: initial-administrator command.
- `alembic/`: migration environment and versioned revisions.

See the [domain module guide](app/modules/README.md) for ownership and integration.
The `_blueprint` directory provides a module template.

The application lifespan opens `core.database.database_scope()` and stores its
session factory in `app.state.module_session_factory`. Request dependencies own
individual sessions; shutdown disposes the engine. The HTTP application does not
run migrations or initialize users during startup.

## Initial administrator

Set `FIRST_SUPERUSER` to the administrator email and provide either
`FIRST_SUPERUSER_PASSWORD` or `FIRST_SUPERUSER_PASSWORD_FILE`. A configured file
wins over the environment password; its final line ending is removed.
`FIRST_SUPERUSER_DISPLAY_NAME` defaults to `Administrator`.

Run `uv run --locked python -m app.initial_data` after migrations. A new administrator
requires a non-default password of 8–128 characters. If the email already exists,
the command leaves the account, privileges and password unchanged. These settings
belong to `BootstrapSettings` in `app/modules/users/config.py` and are loaded only
for initialization.

Service-account addresses use `SERVICE_ACCOUNT_DOMAIN`, defaulting to
`service-account.internal`. Changing this setting affects newly created service
accounts; existing addresses remain unchanged.

## Migrations

`alembic/env.py` obtains the database URL from `get_database_settings()`, loads the
domain models through `app.modules.registry.load_models()` and uses
`app.core.models.mapper_registry.metadata`. Register each new domain with ORM tables
in `registry.py` before generating migrations.

To check whether a new domain or a model change needs a migration, run from
`backend/` against a reachable database already upgraded to the existing migration
head:

```console
uv run --locked alembic check
```

This compares registered model metadata with the database using autogeneration.
It returns a nonzero exit status if pending schema operations are detected; it
does not create a revision or apply migrations. It checks all registered models,
not only the new domain. Unregistered domains are not included, and this is not a
validation of module business logic or a guarantee that every schema difference
can be detected.

After changing table definitions, generate and review a revision:

```console
uv run --locked alembic revision --autogenerate -m "Describe the schema change"
```

Review the generated operations under `backend/alembic/versions/`, then apply them:

```console
uv run --locked alembic upgrade head
```

Commit reviewed revisions with the corresponding model changes. Model imports and
application startup do not create tables.

## Frontend

`SERVE_FRONTEND=true` enables frontend serving after API registration.
`SERVE_FRONTEND_PATH` overrides the default `app/frontend/` directory. The selected
directory must contain the built frontend; build it from the repository root with
`bun run build`.


## Celery worker monitoring and live events

Start workers from `backend/` with `uv run python -m app.workers.main`.
In VS Code, use **Backend: Celery Worker (.env)** or
**Full stack: Backend + Worker + Frontend**. The starter loads the root `.env`,
uses the prefork pool, and configures application logging.
Restart existing workers after deploying the monitoring adapters. Give concurrent
workers unique Celery hostnames (`WORKER_NAME`) so control commands remain unambiguous.
API, producers and workers must share `CELERY_BROKER_URL`, `WORKER_TRACKING_URL`
(or its broker-URL default), `WORKER_TRACKING_PREFIX`, `DATABASE_URL` and the apps'
`WEBAPPS_ROOT` storage. Redis/Valkey is required for monitoring; no additional
package, migration, result backend or monitoring service is needed.

| Setting | Default | Purpose |
| --- | --- | --- |
| `WORKER_NAME` | `modular@%h` | Worker hostname; Celery expands `%h` |
| `WORKER_CONCURRENCY` | `1` | Parallel worker processes |
| `WORKER_CONTEXT` | `worker` | Startup log label; does not select tasks or queues |
| `WORKER_TRACKING_URL` | `CELERY_BROKER_URL` | Redis/Valkey monitoring and Pub/Sub connection |
| `WORKER_TRACKING_PREFIX` | `modular-app:workers` | Namespace; use a different prefix per environment |
| `WORKER_HEARTBEAT_SECONDS` | `5` | Supervisor heartbeat interval |
| `WORKER_LEASE_SECONDS` | `20` | Presence lease; at least three heartbeat intervals |
| `WORKER_RETENTION_SECONDS` | `86400` | Retain worker metadata after its last heartbeat |
| `WORKER_TASK_RETENTION_SECONDS` | `86400` | Retain task metadata after its last update |
| `WORKER_TRACKING_LIMIT` | `2000` | Maximum indexed workers and tasks per namespace |

**Admin → Workers** is restricted to active superusers. It shows worker instance
IDs, idle/busy/offline state, last heartbeat, queues, registered task types, and
paginated task status with optional progress. Each worker start receives a new
instance ID. Graceful shutdown publishes offline; a crash expires its lease.
A lost worker lease makes unfinished tasks *unknown*, not failed. Neither lease
expiry nor telemetry failure unlocks an application's active SQL job.

Task transitions are recorded by Celery signals; apps publish authoritative
completion and progress at safe checkpoints. Late messages cannot overwrite a
terminal state. Redis records expire and the indexes are bounded. Arguments,
results, exception details and credentials are not copied to monitoring storage.
The existing application-job table still coordinates app installations; this
feature adds no SQL history. Publishing or execution can continue if monitoring
is unavailable, so telemetry is best-effort, not an execution audit.

The generic `core/events.py` subscriber transports Redis Pub/Sub invalidations.
`GET /workers/events` sends authenticated server-sent events, with a fresh
superuser check on reconnect at least every minute. Authentication uses request
headers, never URL tokens, and its DB session closes before streaming. The
frontend reconnects with backoff, refreshes snapshots after reconnect, and keeps
15-second polling as recovery for missed notifications or an unavailable stream.
Streaming responses disable proxy buffering; proxies must also permit streaming.
Subscriptions and heartbeat threads release their resources on shutdown.

Pending application jobs are cancelled atomically in their existing SQL record.
Running apps receive a cooperative cancellation request and stop at a checkpoint
before activation; downloads/extraction already in progress finish first. Work
past its final checkpoint can still succeed. Other task types support pending
revocation only; worker processes are never force-terminated. Cancelling an
unknown task or retrying an arbitrary task is not inferred from monitoring data.
Use the Apps page for a new domain-validated installation/check/update attempt.


## Configurable container commands

The root `.env` accepts JSON arrays for `CONTAINER_COMMAND`, `COMPOSE_COMMAND`
and `CONTAINER_SERVICES`. Tool defaults are `["docker"]`, `["docker", "compose"]`
and `["valkey"]`. The example environment selects `["podman"]` and
`["podman-compose"]`; set `CONTAINER_SERVICES=["valkey","postgres"]` to select
both infrastructure services. Configure the PostgreSQL credentials required by
the existing Compose file when using it.

From the repository root, `bash scripts/containers.sh start` starts exactly the
selected services using `up -d --no-deps`. `stop`, `restart` and `status` use the
same selection. Dependencies must be included explicitly. `CONTAINER_SERVICES=[]`
is a no-op and never expands to all services. Add `--dry-run` to review the command
without invoking the container engine. These operations do not delete volumes.

`bash scripts/container.sh ...` and `bash scripts/compose.sh ...` remain raw
command wrappers: their explicit arguments are forwarded unchanged and are not
filtered by `CONTAINER_SERVICES`. Commands run from the repository root, with
Compose's normal configuration discovery, without shell evaluation. The new
`containers.sh` entry point does not depend on the archived local process manager.


`COMPOSE_PROFILES` uses Compose's comma-separated format, for example
`COMPOSE_PROFILES=postgres,debug`; an empty value enables no additional profiles.
The wrappers read it from the root `.env` (process environment takes precedence)
and pass it to Compose. `--dry-run` shows the effective profile value.
`CONTAINER_SERVICES` still limits selected-service operations: enabling a profile
does not append additional services to that list. Raw `compose.sh up` uses normal
[Compose profile semantics](https://docs.docker.com/compose/how-tos/profiles/).

## User apps, launch sessions and audit

**My apps** lists enabled catalog entries permitted by `apps:read` and
`apps:launch:<slug>` (or `apps:launch:*`). Managers do not automatically gain launch
rights; active superusers retain their usual bypass. The sidebar and catalog use
`GET /apps/menu`, while the separate Admin → Apps page manages catalog entries.

`POST /apps/{app_id}/launch` checks access again. External apps use their configured
URL; installed releases receive an app/user/release-scoped random capability URL.
App sessions live only in Redis/Valkey using `WORKER_TRACKING_URL` (falling back to
`CELERY_BROKER_URL`), under a separate app-session key namespace. Redis stores only
a hash of the capability plus the user, app, generation and revision.
`APP_LAUNCH_TTL_SECONDS` defaults to 900 (60–3600). While the app page remains open,
the authenticated frontend calls `POST /apps/{app_id}/session/renew` every third
of that interval and on focus/reconnection. Only the session owner can renew an
unexpired session. The asset URL and iframe remain unchanged, preserving app state
and device connections. Renewals are not additional launch audit events.
Closing the host page stops renewal, including for an app opened in a separate
window. Browser suspension may delay timers past expiry; expired sessions must
be reopened. Redis loss makes sessions unavailable; it never bypasses access checks.
Manual **Reload app** creates a fresh session and reloads the frame. Existing JWT
launch URLs from before this change must be reopened once. Renewal failures show
an inline message without unloading the frame. Asset requests recheck the user's active status, launch rights,
app enablement and release revision. Tickets cannot authenticate normal API calls.
They are not stored in audit messages. API and frontend may run on different origins.

Local app content is sandboxed both by HTTP Content-Security-Policy and by the
iframe by default (`trusted_content=false`). Scripts, forms and downloads work, but access to the main frontend's
storage, cookies and DOM is blocked. Consequently localStorage, IndexedDB and
service workers are unavailable in these isolated app sessions. The admin option
**Trusted app content** enables `allow-same-origin` in both sandbox policies and
delegates Serial/USB permissions to the iframe. Enable it only for trusted apps:
when served on the main frontend origin, they can access its storage and login
tokens. Existing apps remain isolated after the migration. Changing this option
invalidates existing launch tickets; reopen the app afterward. Packages must
use relative asset URLs (including module imports); root-relative URLs and
server-side SPA route fallback are not provided. External sites can refuse
embedding via their own response headers; configure those apps to open separately.

The existing audit table records `apps.create`, `apps.update`, `apps.delete`,
`apps.launch`, manual dispatch requests, and queued/succeeded/failed/cancelled job
outcomes. User actions include the caller and client IP; worker outcomes use
`worker` and correlate through `app_id` and `job_id`. Configuration values, launch
tickets and uploaded content are excluded. Audit rows commit with domain changes.

Deleting an app requires `apps:manage` and no queued/running job. It removes its
catalog entry, job records and individual launch permission assignments, then
cleans up captured release files. Wildcard permissions and audit rows remain.
A cleanup failure is reported and audited; orphan files cannot be launched through
the removed catalog entry. No migration is required for these additions.


Public browser apps: enable **Public access** (`public_access`, default false) in
Admin → Apps, then use **Open public app** to obtain the direct URL. Installed files
are served at `/api/v1/apps/{slug}/public/{asset_path}` without authentication,
launch permissions, Redis sessions, expiration or automatic renewal. The existing
sandbox/trusted-content setting still applies. Management remains authenticated;
the catalog UI still requires login and `apps:read`, but includes public apps
without individual launch grants. Disabling public access or the app blocks new
public file requests immediately; already loaded content cannot be withdrawn.
Public URLs use the current release. External apps retain their own authentication.


Notes are available from the sidebar and the dashboard's Recent notes section.
Each note has a title, plain text, tags and a creator-controlled Private/Shared
setting. Private notes remain visible only to their creator, including against
other superusers. Shared notes are visible to users with `notes:read`; users with
`notes:write` can edit them. Only the creator can change visibility or delete
(`notes:delete`). Apply migration `f29d6e01c348` before using Notes. It seeds read
access for viewer, and read/write/delete access for user/admin. No Redis is needed.

### OIDC login

Configure a provider under **OIDC / SSO**: enable it, set its slug, issuer, client
ID and (for confidential clients) secret. Set `OIDC_ENC_KEY` before storing a
secret. Register the displayed callback URL with the provider. An optional
Discovery URL overrides the standard issuer discovery document.

The backend exposes `/api/v1/oidc/{slug}/start` and
`/api/v1/oidc/{slug}/callback`; `/api/v1/oidc/public-info` supplies the login
buttons and their start URLs. Login uses Authorization Code + PKCE S256,
browser-bound state, nonce and signed ID-token verification (RSA/ECDSA).
Providers may use `client_secret_basic`, `client_secret_post` or public-client
`none` token authentication. No provider tokens are persisted.

Set **App settings → Public URL** to the externally accessible application URL.
The frontend and `/api` must be reachable through that origin. For Vite development,
set it to the frontend URL (for example `http://127.0.0.1:5173`); Vite proxies
`/api` to `VITE_API_URL`, falling back to `http://127.0.0.1:8000`.

A verified provider email can provision a new passwordless user when the
provider's **Automatically create users** option is enabled. This is independent
of local password registration. Existing accounts are recognized by their
stored `(issuer, subject)` identity; matching emails alone never link accounts.
Existing users manage their identities under **User settings → OIDC accounts**.
Adding a link requires both a live local browser session and provider authentication;
the original session must confirm the verified callback within 60 seconds. Provider
identities already owned by another user cannot be reassigned. Linking does not
require matching email addresses or automatic user creation.

Unlinking requires another usable login method and revokes sessions created through
the removed identity. It also clears that issuer's provider-owned role grants; manual
roles remain unchanged. Removing the identity used by the current session signs the
user out. Inactive users and service accounts cannot use this flow.

Group mappings synchronize provider-owned role grants on login, without changing
manual role assignments. Missing groups remove that provider's grants. Disabled
providers no longer contribute those permissions. The application superuser flag
is never derived from provider claims.

The callback redirects with a browser-bound, single-use code in the URL fragment
(valid for 60 seconds). The frontend clears the fragment and exchanges the code
via `POST /api/v1/oidc/complete` for a normal revocable application session.
Bearer tokens never appear in redirect URLs. A failed/expired exchange requires
a new login. Apply the migration before using the new flow.

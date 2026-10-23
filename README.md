# Modular App

A FastAPI backend and React frontend for browser apps, private and shared notes,
user and role management, and Celery workers. The dashboard provides app shortcuts
and recent notes. Navigation follows the signed-in user's permissions.

## Requirements

- Python 3.14 and [uv](https://docs.astral.sh/uv/).
- [Bun](https://bun.sh/) for frontend dependencies, development and builds.
- SQLite or PostgreSQL for application data.
- Redis/Valkey for Celery, worker tracking and protected browser-app sessions.
- Docker Compose or Podman with a Compose provider if running supporting services
  in containers. The supplied Compose file contains Valkey and optional PostgreSQL,
  not a complete API/frontend deployment.

## Local setup

Run from the repository root unless a different directory is specified.
Copy `.env.example` to `.env` if no configuration exists; preserve existing values.
The example also contains settings from the older implementation. Use
[backend configuration](backend/README.md) for the current settings and entrypoints.

Configure `PROJECT_NAME`, `FASTAPI_ENV=development`, `DATABASE_URL`, a non-default
`SECRET_KEY`, and `FIRST_SUPERUSER` / `FIRST_SUPERUSER_PASSWORD`. `DEBUG` must be a
boolean. Relative SQLite and `WEBAPPS_ROOT` paths resolve from the process working
directory; run API and worker commands from `backend/` consistently.

Install backend dependencies and prepare the database from `backend/`:

```bash
cd backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.initial_data
```

Migrations create tables and seed permissions. Apply them before using new modules;
API startup does not migrate the database. Existing administrator accounts are not
modified by initial-data setup.

Install and build the frontend from the repository root:

```bash
bun install --frozen-lockfile
bun run --filter frontend build
```

Set `SERVE_FRONTEND=true` in `.env`, then start FastAPI from `backend/`:

```bash
uv run --locked fastapi dev app/main.py
```

Open <http://localhost:8000/>. FastAPI serves the compiled frontend from
`backend/app/frontend/`. **Rebuild after frontend changes**; restarting the API or
regenerating the API client alone does not update the served pages.

For frontend development with live updates, see [frontend setup](frontend/README.md).

## Supporting services and workers

Configure `CONTAINER_COMMAND`, `COMPOSE_COMMAND` and `CONTAINER_SERVICES` in the root
`.env`. Command and service settings are JSON arrays. `COMPOSE_PROFILES` is a
comma-separated string; PostgreSQL uses the `postgres` profile. Valkey needs no
profile. An empty `CONTAINER_SERVICES` disables selected-service operations.

From the repository root:

```bash
bash scripts/containers.sh start
bash scripts/containers.sh status
bash scripts/compose.sh logs --tail=100 -f valkey
bash scripts/containers.sh stop
```

Set `CELERY_BROKER_URL` to the reachable Redis/Valkey URL. In another terminal,
start the worker from `backend/`:

```bash
uv run --locked python -m app.workers.main
```

`WORKER_NAME`, `WORKER_CONCURRENCY` and `WORKER_CONTEXT` configure the worker starter.
`WORKER_TRACKING_URL` optionally separates tracking and app sessions from the broker.
See [backend documentation](backend/README.md) for retention and lifecycle settings.

## Pages and permissions

| Page | Route | Purpose |
| --- | --- | --- |
| Dashboard | `/` | Start available apps and open recent notes. |
| Apps | `/applications` | User app catalog and embedded app launch; requires `apps:read`. Protected apps also require `apps:launch:<slug>` or `apps:launch:*`. |
| Admin → Apps | `/apps` | Configure apps, install/update/rollback releases and delete apps; requires `apps:read` and `apps:manage`. |
| Notes | `/notes` | Titles, text, tags, search and private/shared visibility. |
| Settings | `/settings` | Profile, password and own API keys. |
| Administration | `/admin` | Users, roles and permissions, according to administrative access. |
| Workers | `/workers` | Superuser view of worker presence, tasks and cancellation. |
| Logs | `/logs` | Audit entries; requires `audit:read`. |

Browser apps support external URLs, ZIP uploads and GitHub releases. Installed files
live under `WEBAPPS_ROOT`; configuration and release jobs use the database.
Protected app sessions renew through Redis without reloading the frame while their
host page remains open. **Public access** provides a direct link without login,
sessions or renewal. Public installed apps can be served without Redis, but their
installation/update jobs still require Celery and its broker.

**Trusted app content** allows browser storage and delegates Serial/USB access.
Only enable it for trusted apps: content on the frontend's origin can access its
storage. A separate option lets the frame fill the available content area.

Notes default to private. Shared notes can be read with `notes:read` and edited with
`notes:write`; only the creator can change visibility or delete with `notes:delete`.
Even superusers cannot read another user's private notes. Worker tracking is
short-lived Redis data; app release jobs and audit entries remain in SQL.

## API client and checks

After backend API changes, regenerate the client from the repository root:

```bash
uv run bash scripts/generate-client.sh
```

This imports the backend to export OpenAPI, generates `frontend/src/client/`, then
runs the frontend formatter/linter with automatic fixes. It does not require a
running API or run migrations. Review its changes, then rebuild the frontend.
App-file routes excluded from OpenAPI do not generate SDK methods.

Swagger is at <http://localhost:8000/docs>, ReDoc at `/redoc`, and OpenAPI at
`/api/v1/openapi.json`, when `FASTAPI_ENV` is `development` or `test`.
See the backend/frontend READMEs for linting and test commands.

## Documentation and legacy scripts

- [Backend](backend/README.md): settings, migrations, scripts, apps and workers.
- [Domain modules](backend/app/modules/README.md): structure, registration and extensions.
- [Frontend](frontend/README.md): Vite development, builds, generated files and Playwright.
- [Existing documentation index](docs/README.md): includes older architecture guides;
  paths such as `/webapps`, `/settings/menu` and `/tasks/history` describe the previous UI.

The root scripts `bootstrap.sh`, `start.sh`, `restart.sh`, `status.sh`, `logs.sh`,
`stop.sh`, `build.sh` and `migrate.sh` belong to the previous workflow and are not the
startup instructions for this backend. In particular, `scripts/dev.py` still uses
legacy imports and entrypoints. Use the explicit commands above. The previous
README contents are preserved under `.local/readme-backups/`.

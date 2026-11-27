# Installation and operations

[Documentation](README.md) · [Settings](settings.md) · [Lifecycle](events.md)

## Minimum requirements

- Python **3.14** and `uv`; use dependency versions from the lockfiles.
- Bun for frontend dependencies, development, and builds. Serving an already built
  frontend does not require a running Bun process.
- SQLite with a writable database directory, or a reachable PostgreSQL database.
- Redis/Valkey for Celery, worker monitoring, and protected browser-app sessions.
- A modern browser; HTTPS for production authentication and outbound webhooks.
- Docker/Podman with Compose only when using the supplied infrastructure containers.
- Optional: `ffmpeg` on the API host renders [timelapses](cameras.md) as MP4
  (without it they are kept as MJPEG); `pcscd` next to an agent for
  [NFC readers](filaments.md#nfc-reader-on-an-agent).
- Printers are reached through [agents](agents.md) in their LAN; Spoolman/FilaMan,
  Home Assistant and SMTP/Pushover are optional integrations.

There is no measured minimum RAM/CPU specification. Resource usage depends on
concurrent worker processes, plugins, and installed apps. Archive limits are in
the settings reference. The Compose file starts Valkey and optional PostgreSQL,
not a complete API/worker/frontend deployment.

## Initial installation

Commands refer to the repository root unless stated otherwise. Preserve an existing
`.env`; for a new installation, copy `.env.example` to `.env`. The template also
contains legacy settings; use the [current settings reference](settings.md).

1. Configure `PROJECT_NAME`, `DATABASE_URL`, `SECRET_KEY`, `FASTAPI_ENV`, and bootstrap
   administrator settings. `DEBUG` must be a boolean value.
2. Provide the required database and Redis/Valkey. The scripts
   `scripts/containers.sh start` and `scripts/compose.sh` use the `CONTAINER_*` and
   `COMPOSE_*` settings; see the [backend reference](../backend/README.md#configurable-container-commands).
3. From `backend/`, run `uv sync --locked`, `uv run --locked alembic upgrade head`,
   and `uv run --locked python -m app.initial_data`, in that order.
4. From the root, run `bun install --frozen-lockfile` and
   `bun run --filter frontend build`.
5. For same-origin hosting, set `SERVE_FRONTEND=true`; start the API from `backend/`.

API startup runs **neither migrations nor administrator initialization**.
An existing bootstrap user is not overwritten.

## Starting processes

```mermaid
flowchart LR
    Browser["Browser / React"] --> API["FastAPI"]
    API --> DB[("SQL database")]
    API --> Broker[("Celery broker")]
    Beat["Celery Beat: one per deployment"] -->|"Schedule-check task every 30 seconds"| Broker
    Broker --> Worker["Celery worker"]
    Worker -->|"Check schedules and claim jobs"| DB
    Worker -->|"Publish scheduled jobs"| Broker
    API --> Tracking[("Redis / Valkey tracking and app sessions")]
    Worker --> Tracking
    Broker -.->|"Native events"| Monitor["Optional event monitor"]
    Monitor --> Tracking
    API --> Files["Shared installed-app files"]
    Worker --> Files
```

The broker and tracking store can use the same Redis/Valkey service. Beat requests
schedule checks; workers perform the database work. The optional monitor observes
technical events and does not execute jobs.


Run each process in its own terminal or under a process manager.
All commands below run from `backend/`:

| Process | Command | Purpose |
| --- | --- | --- |
| API, development | `uv run --locked uvicorn app.main:app --reload` | HTTP and optional built frontend; development reload |
| API, regular operation | `uv run --locked uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers` | HTTP without development reload; configure bind address/port for your environment |
| Worker | `uv run --locked python -m app.workers.main` | Installations and general background jobs |
| Scheduler | `uv run --locked python -m app.workers.beat` | Request a check of due database schedules every 30 seconds |
| Event monitor, optional | `uv run --locked python -m app.workers.event_monitor` | Feed native Celery events into existing monitoring |

Uvicorn trusts proxy headers only from `FORWARDED_ALLOW_IPS` (default:
`127.0.0.1,::1`), as with the previous FastAPI CLI launch. Set this variable
to the trusted proxy addresses when deploying behind a reverse proxy.

Run **one API process** per deployment: it holds the agent and device
connections and runs the print-farm background loops (print tracking,
production dispatch, automatic switch-off, offline watch, camera capture,
notifications). Run Beat **exactly once per deployment**. Its PID protection applies only to the
local state path `backend/data/celery/`; it does not replace deployment coordination.
Beat still needs a worker. An API process alone does not execute jobs. The event
monitor is neither a scheduler nor durable result storage. For production, configure
restart behavior, TLS, and process signals in your process manager/reverse proxy.

API and workers must share the database, broker configuration, and, for app
installations, `WEBAPPS_ROOT`. API replicas need the same plugin packages under
`PLUGINS_DIR`. Relative paths depend on the working directory. Across hosts, use
appropriate shared/persistent storage.

## Selective local process management

On Linux, use the existing shell scripts from the repository root with service
names. They delegate to the shared `scripts/processes.py` manager. The manager itself uses only the standard library; backend
children use the workspace `.venv/bin/python` and frontend uses `bun` from PATH.

| Command | Effect |
| --- | --- |
| `bash scripts/start.sh api worker beat` | Start only the selected processes |
| `bash scripts/start.sh all` | Start worker, monitor, API, frontend, then Beat |
| `bash scripts/status.sh` | Show all managed processes; exit 1 if any selected process is stopped |
| `bash scripts/logs.sh beat worker --follow` | Follow selected logs; Ctrl+C ends viewing, not the services |
| `bash scripts/logs.sh api --lines 200` | Print recent API output |
| `bash scripts/stop.sh beat` | Stop only the managed scheduler |
| `bash scripts/stop.sh all --timeout 60` | Stop in reverse startup order, allowing up to 60 seconds per process |

Use `bash scripts/restart.sh api worker beat` to stop all selected services in
reverse order, then start them in normal order. Missing executables are checked
before stopping anything; a stop failure aborts restart without starting replacements.
Unselected processes remain untouched. No dependencies are selected automatically.

Start/stop/restart require explicit services or `all`; status/logs default to all. Repeated
start does not duplicate an already managed process. Logs append under
`.run/processes/<service>.log`; ownership records include Linux boot identity and
process start time, so stale PIDs are not blindly signalled. A command lock serializes
start/stop/restart operations. Stop sends SIGTERM, lets backend parents stop their children,
and never escalates to SIGKILL. A timeout retains the record and stops the sequence
before lower-level services are stopped. Inspect status/logs and retry later.

These are local development helpers, not a production supervisor: there is no
health/readiness probe, automatic restart, log rotation, database migration, or
container startup. A process surviving the short startup check can still fail later.
API binds to `127.0.0.1:8000` without reload; frontend uses `127.0.0.1:5173` with a
strict port. Configure the frontend API origin and backend CORS as described below.
Backend settings load the root `.env` through the application; this script does not
source it as shell code. Services started in terminals or VS Code are not adopted
or stopped. Do not run a second Beat through a different launcher.

For debugging, choose **Backend: Celery Beat (.env)** in VS Code, or
**Full stack: Backend + Worker + Beat + Frontend**. These use the existing backend
working directory, workspace Python, and root `.env`. Stop debug sessions in VS Code;
they are independent of the process-manager records.

## Frontend development

Set `VITE_API_URL=http://localhost:8000` in `frontend/.env`; allow
`CORS_ORIGINS=http://localhost:5173` in the backend. Run
`bun run --filter frontend dev` from the root and open port 5173. Leave
`VITE_API_URL` empty for a frontend served at the API's origin. Vite settings are
embedded at build time: rebuild after changes. See the [frontend reference](../frontend/README.md).

## Stopping, updating, and backups

For an orderly shutdown, stop Beat first, stop accepting API traffic/stop the API,
allow active worker requests to finish, stop the event monitor, and stop the
broker/database last. Use Ctrl+C during development, or regular SIGTERM/the process
manager's stop command in production. Forced termination cannot guarantee cleanup
hooks. The event monitor exits cleanly on SIGTERM or SIGINT, including while
waiting for events or reconnecting to an unavailable broker. Stopping a plugin
affects its local instance, not already started jobs.

Before schema/version updates, back up the database and required files. Stop APIs
and workers using old models during incompatible migrations, install dependencies,
apply migrations, rebuild the frontend, and start processes on the same version.
Do not let multiple instances migrate concurrently. Back up `WEBAPPS_ROOT`,
`PLUGINS_DIR`, and persistent broker data alongside the database. Verify restoration
in a separate environment.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Missing tables | Apply migrations to the `DATABASE_URL` actually in use |
| Old frontend page | Frontend build and `SERVE_FRONTEND_PATH`; restarting the API does not replace a build |
| Schedule does not run | Enabled state, next run, Beat, worker, and shared broker URL |
| Job stays queued/retrying | Worker/broker and dispatch error in details; scheduled jobs are republished |
| Job stays running after a crash | Investigate the external effect; uncertain effects are not replayed automatically |
| Plugin missing/failing | Resolved plugin path and import errors on Plugins, package structure, and logs |
| Offline worker remains visible | Its lease expired; the historical entry remains until retention expires |
| Extra log fields missing | Use `LOG_FORMAT=json`; text output does not show all structured fields |

## Setup, builds, and script ownership

| Script | Current purpose |
| --- | --- |
| `scripts/bootstrap.sh` | Install locked backend/frontend dependencies, apply backend migrations, initialize the administrator, build the frontend; never starts services |
| `scripts/migrate.sh` | Run Alembic from `backend/`; defaults to `upgrade head`, forwards explicit arguments |
| `scripts/build.sh` | Build the local Bun/Vite frontend by default; container builds require `--compose-file FILE` |
| `scripts/containers.sh` | Manage selected infrastructure services using the configured Compose command |
| `scripts/compose.sh`, `scripts/container.sh` | Direct Compose/container command wrappers for Docker or Podman |
| `scripts/generate-client.sh` | Generate the frontend API client |
| `scripts/check-updates.sh` | Check dependency updates; explicit `--sync` updates the lock/install |
| `scripts/transfer_database.py` | Transfer current registered tables between PostgreSQL and SQLite |

Bootstrap requires a configured root `.env`. If missing, it copies `.env.example`
and stops so you can configure it before any database changes. It preserves an
existing `.env`. A reachable database and appropriate bootstrap administrator values
are required. Use `--help` to inspect bootstrap without changes.

Run database transfer from the repository root using
`uv run --project backend python scripts/transfer_database.py --help`.
Source/target URLs can be supplied through `SOURCE_DATABASE_URL`/`TARGET_DATABASE_URL`;
the target otherwise comes from `DATABASE_URL`. Relative SQLite paths resolve from
`backend/`, matching the application. Source must be at current Alembic head;
full transfer requires an empty target, while `--data-only` requires a prepared
matching schema. Explicit `--data-only --replace-data` replaces all target rows.
Stop writers and back up first; no actual transfer is performed during setup.

Use `python -m app.initial_data` from `backend/` to create the first administrator;
older helper scripts (`dev.py`, `smoke.py`, `create_admin.py`) no longer exist.

## Containers

Images are built from `backend/Dockerfile` (build context: repository root).
Always pass a target; `compose.app.yml` does that for you.

| Image (target) | Tag suffix | Platforms | Contents |
| --- | --- | --- | --- |
| `modular-app` (`app`) | – | amd64 | API with built frontend, worker, beat, migrate |
| `modular-app` (`app-ffmpeg`) | `-ffmpeg` | amd64 | `app` plus ffmpeg for MP4 timelapses (about 450 MB more) |
| `modular-app-agent` (`agent`) | – | amd64 | LAN agent, own small venv (dependency group `agent`) |
| `modular-app-agent` (`agent-nfc`) | `-nfc` | amd64 | `agent` plus the PC/SC library for NFC readers (module `nfc`) |

The application image runs one role per container, chosen by the command
argument of its entrypoint (`backend/scripts/entrypoint.sh`); every other
command runs as given, e.g. `python -m app.core.storage.migrate`:

| Command | Process | Notes |
| --- | --- | --- |
| `api` (default) | `uvicorn app.main:app` | Serves the built frontend; exactly one per deployment (background loops, agent and device connections); `PORT` (default 8000) |
| `worker` | `app.workers.main` | Scale by adding containers with unique `WORKER_NAME`s |
| `beat` | `app.workers.beat` | Exactly one |
| `migrate` | `scripts/prestart.sh` | Migrations and initial data, then exits; run before api/worker/beat |

All roles of a deployment use the same image tag, so API, worker and schema
always match. The image health check only probes the `api` role; other roles
report healthy. (Podman ignores `HEALTHCHECK` when it builds OCI images; Docker
and Buildx keep it.) The running version (`APP_VERSION`, `APP_REVISION`, set as
build arguments) appears in the footer and at `GET /api/v1/utils/version`
(signed in); outside images it is `dev`.

### Compose

`compose.app.yml` runs valkey, migrate, api, worker and beat (agents with the
profiles `agent`/`agent-nfc`). Image names come from `APP_IMAGE`, `AGENT_IMAGE`
and `APP_TAG` in `.env` (default `modular-app:local`):

- **From the registry:** set `APP_IMAGE`, `AGENT_IMAGE` and `APP_TAG` (e.g.
  `1.2.3`), then `docker compose -f compose.app.yml pull` and `up -d`.
- **Built locally:** `bash scripts/build.sh --compose-file compose.app.yml all`
  (`--profile agent agent` for the agent; `--no-cache`, `--pull`, `--dry-run`).
  `APP_VERSION`/`APP_REVISION` in `.env` set the shown version.

All state lives in the `/app/data` volume. Compose overrides the Valkey URLs and
data paths from `.env`; set `CONTAINER_DATABASE_URL` for PostgreSQL (the
PostgreSQL service of `docker-compose.yml` belongs to another Compose project;
use the host address) and `API_PORT` for another published port. `.env` must
contain `SECRET_KEY` and the bootstrap administrator, because `migrate` runs
`app.initial_data`; a `FIRST_SUPERUSER_PASSWORD_FILE` must be a path inside the
container. Behind a reverse proxy set `FORWARDED_ALLOW_IPS`.

Camera timelapses are stored as MJPEG unless ffmpeg is available. For MP4, set
`API_IMAGE_VARIANT=-ffmpeg`: only the api then runs from the `-ffmpeg` image,
because only the API process renders timelapses; worker, beat and migrate keep
the smaller image. The optional event monitor is not containerized. Container
lifecycle remains under Compose wrappers, separate from local PID management.

### CI and registry

Two workflows run on Forgejo Actions (Forgejo 17, runner 13 with the Kubernetes plugin):

| Workflow | Trigger | Work |
| --- | --- | --- |
| `.forgejo/workflows/build.yml` | Pushes and pull requests that change build-relevant files (see below) | ruff (lint, format check), pytest with a Valkey service, Biome, `tsc`, frontend unit tests; mypy is not a gate yet (legacy errors) |
| | Push to `main`, tags `v*`, manual | After the checks: the four images above, built with Buildx and pushed to the instance's container registry as `<host>/<owner>/modular-app` and `…/modular-app-agent`; amd64 only (the runner nodes have no QEMU/binfmt_misc for arm64) |
| | Tags `v*` | The agent package `modular-app-agent` (wheel and sdist) to the PyPI registry ([Agents](agents.md#python-package)) |
| `.forgejo/workflows/firmware.yml` | Pushes and pull requests touching `firmware/` | Native tests and the builds for esp32s3 and esp32 |
| | Push to `main`, manual | `firmware.bin` of both boards as generic package `station-firmware` ([Devices](devices.md#firmware-updates)) |

The build workflow runs only when a push or pull request changes
`backend/`, `frontend/`, `package.json`, `bun.lock`, `pyproject.toml`,
`uv.lock`, `.python-version`, `LICENSE`, `.dockerignore`, or the workflow and
its helpers in `.forgejo/`; Markdown files do not count, except
`backend/README.md` (part of the Python package). Changes only to `docs/`, the
root README, `firmware/` (own workflow) or other files skip it. Tags `v*` and
manual runs (`workflow_dispatch`) build regardless.

The build workflow uses `UV_LINK_MODE=copy` for container cache compatibility and
reports the 20 slowest pytest phases. Tests copy an empty SQLite schema built
once per session into a separate database per test. Explicit `TEST_DATABASE_URL`
runs retain schema creation and cleanup for each test.

| Git ref | Image tags |
| --- | --- |
| Tag `v1.2.3` | `1.2.3`, `1.2`, `latest`, `sha-<commit>` (each with the variant suffix, e.g. `1.2.3-ffmpeg`) |
| Branch `main` | `main`, `sha-<commit>` |

A release is a Git tag `vMAJOR.MINOR.PATCH` on `main`. The version in the app,
the images and the agent package is the tag without `v`, or `<branch>-<commit>`
for branch builds (no agent package then). Layers are cached in the registry
(`buildcache` tags). Packages that already exist are kept, so reruns succeed;
Forgejo does not overwrite a published version.

Runner and repository setup:

- A runner with the labels `ubuntu-latest` and `docker` (forgejo-runner with
  the Kubernetes plugin: every job is its own pod). Every job runs in the image
  `node:24-trixie` (the current actions need Node 24), so the image behind the
  label does not matter. The image job runs on `docker`: its pod has a
  Docker-in-Docker sidecar with `DOCKER_HOST`, `DOCKER_TLS_VERIFY` and
  `DOCKER_CERT_PATH` preset; the job installs only the Docker CLI. Images are
  amd64 only; for an arm64 agent build it locally with `compose.app.yml`
  (the Dockerfile itself supports arm64).
  `services:` (Valkey) run as separate pods next to the job pod.
- Actions use short names (`actions/checkout@v7`, `docker/build-push-action@v7`,
  …); Forgejo resolves them on data.forgejo.org, which mirrors all of them, so
  no full URLs are needed. The runner needs outbound access to it.
- Configure a Forgejo Authorized Integration of type **Forgejo Actions (Local)**
  for this repository, with package read/write (`write:package`). Leave the
  workflow filename empty to cover both workflows; set the Git reference to
  `{refs/heads/main,refs/tags/v*}` and allow `push` and `workflow_dispatch`.
- Store its generated Audience as the Actions variable `REGISTRY_AUDIENCE`.
  Both workflows request masked, short-lived OIDC tokens before publishing;
  no personal token or `REGISTRY_USER` is needed. Without the audience, image
  and agent-package jobs and firmware upload steps are skipped; checks still run.
  The integration owner must have write access to the package namespace.
  See [Authorized Integrations](https://forgejo.org/docs/latest/user/api/authorized-integrations/).
- OIDC credentials normally expire after one hour. Container builds and pushes
  must finish within the server's configured token lifetime.
- Packages belong to the user or organization that owns the repository; set
  their visibility and link them to the repository in Forgejo.

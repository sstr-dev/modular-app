# Independent containers

The commands below use repository wrappers and read `CONTAINER_COMMAND` and
`COMPOSE_COMMAND` from `.env`. The sample selects Podman and its Compose provider;
Docker remains selectable. See [command configuration](../settings.md#container-commands).
The wrappers require the project's installed `.venv` environment.

## Simple build command

Use `./scripts/build.sh` to build all application containers. It uses the configured Docker
or Podman Compose command and works from any working directory. Run bootstrap once to
prepare the project environment.

| Task | Command |
| --- | --- |
| Build all application containers | `./scripts/build.sh` |
| Build the API and worker | `./scripts/build.sh api worker` |
| Build the frontend container | `./scripts/build.sh frontend` |
| Rebuild without cached layers | `./scripts/build.sh frontend --no-cache` |
| Refresh base images | `./scripts/build.sh all --pull` |
| Build local CSS only | `./scripts/build.sh css` |
| Watch local CSS sources | `./scripts/build.sh css --watch` |
| Preview a build command | `./scripts/build.sh api --dry-run` |
| List targets and options | `./scripts/build.sh --help` |

The frontend target builds the Nginx image, including CSS compilation. The css target
only updates `src/app/frontend/static/css/app.css`. Templates and Python code live in the
API image; rebuild `api` as well when changing them. The all target includes the optional
agent and routing worker images, but does not build or pull infrastructure services.
Builds do not start services, apply database migrations or replace running containers.
Use the startup commands below when you want to run the built images.

## Build and run

The multi-stage `Dockerfile` has separate targets: `api`, `worker`, `flask`, `frontend`,
`migrate` and `agent`. Python builds use `uv sync --locked --no-dev --no-editable` and copy the resulting
virtual environment into runtime images; development tools and uv itself are not included. The frontend image
contains Nginx and compiled static assets, not the Python application runtime. Python
processes use UID 10001 and the frontend uses the upstream unprivileged image user.

```bash
# Prepare .env from .env.example if it does not exist.
./scripts/compose.sh -f compose.app.yml build
./scripts/compose.sh -f compose.app.yml up -d
./scripts/compose.sh -f compose.app.yml ps
```

The UI is at <http://127.0.0.1:8080/>. `FRONTEND_PORT` changes its published host port.
This is a separate Compose project from local infrastructure, so it can coexist with
the local port-8000 stack. Container Valkey has no published host port.

Individual image builds:

```bash
./scripts/container.sh build --target api -t modular-app-api:local .
./scripts/container.sh build --target flask -t modular-app-flask:local .
./scripts/container.sh build --target worker -t modular-app-worker:local .
./scripts/container.sh build --target frontend -t modular-app-frontend:local .
```

The Docker build downloads a pinned, SHA-256-verified Tailwind CLI and compiles CSS from
source. `.dockerignore` excludes credentials, databases, local environments and build caches.
Base images use release-series tags; pin approved digests for a production release process.

## Routing and separation

The API target sets `SERVE_FRONTEND=true` and `MOUNT_FLASK=false`. It renders Jinja pages
and serves API, health, OpenAPI and WebSocket endpoints. Flask runs `python -m app.flask_app.main` on port
8001, using a2wsgi/Uvicorn rather than Flask's development server. The worker runs its
own module-loading entry point and never hosts HTTP.

Nginx serves `/static/` assets, proxies page and installed-app requests to FastAPI, and forwards `/api/`, `/health`, `/docs`, `/openapi.json` and
`/ws` and `/websocket` to `API_UPSTREAM` (default `api:8000`). `/legacy/` strips the prefix and forwards
to `FLASK_UPSTREAM` (default `flask:8001`). WebSocket upgrade headers and timeouts are
configured. The browser uses same-origin URLs, so separate services do not require CORS
or build-time API credentials. Supply reachable upstream host:port values when deploying
images independently. Reload/restart Nginx after an upstream address change.

For a standalone local Flask process:

```bash
python -m app.flask_app.main
# GET http://127.0.0.1:8001/health
```

Local development keeps the integrated defaults unless settings explicitly disable them.

Task tracking uses Valkey DB 4 by default; `TASK_TRACKING_BACKEND=database` selects SQL.
The supplied stack still runs schema migrations for installed modules and optional worker
snapshots, even in Redis tracking mode.

## Database and migration lifecycle

API, Flask, worker and migration containers share `app-data:/app/data` and default to
`sqlite+aiosqlite:////app/data/app.db`. Named volumes initialize directory ownership from
the non-root image. No host SQLite file is copied. For a bind mount, grant the container
user access explicitly. SQLite sharing is suitable for this single-host development
stack, not multi-host scaling or high concurrency.

The one-shot `migrate` service runs `alembic upgrade head`. API, Flask and worker depend on its
successful completion and on a healthy Valkey. The frontend waits for healthy API and
Flask services. The worker receives a 75-second shutdown grace period for the bounded example.

After deploying an image with new migrations, stop API/Flask/worker traffic, run the migration
once and recreate the affected services. Do not depend on an already-exited old migration
container running again automatically:

```bash
./scripts/compose.sh -f compose.app.yml stop api flask worker agent frontend
./scripts/compose.sh -f compose.app.yml run --rm migrate
./scripts/compose.sh -f compose.app.yml up -d --force-recreate api flask worker agent frontend
```

## PostgreSQL profile

Use a container-reachable URL in `.env`:

```dotenv
CONTAINER_DATABASE_URL=postgresql+asyncpg://app:local-development@postgres:5432/app
```

Start PostgreSQL first and wait for readiness before migrating; it is not a dependency
of the SQLite-default application graph:

```bash
./scripts/compose.sh -f compose.app.yml --profile postgres up -d postgres
# Check that PostgreSQL is ready before the next command.
./scripts/compose.sh -f compose.app.yml run --rm migrate
./scripts/compose.sh -f compose.app.yml up -d
```

`POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` must match the URL. Use deployment
secrets outside local development. `CONTAINER_DATABASE_URL` deliberately differs from
local `DATABASE_URL` to avoid accidentally passing host-only URLs into containers.

## Worker presence

API and worker share `WORKER_REGISTRY_URL=redis://valkey:6379/3`. The worker supervisor
refreshes an expiring lease independently of task execution. The frontend proxies the
worker API through its existing `/api/` route. Task assignments remain in the selected tracking backend: Redis by default, SQL when
configured. Redis task TTL is independent of worker lease/metadata retention. Optional
SQL worker snapshots are enabled separately with `WORKER_METADATA_PERSIST=true`.

## Operations and limits

```bash
./scripts/compose.sh -f compose.app.yml logs -f api worker frontend
./scripts/compose.sh -f compose.app.yml down
```

`down` preserves named volumes unless `--volumes` is explicitly supplied. The services
remain development defaults: authentication disabled and no TLS, outbox or crash recovery. Enable
[application authentication](auth.md#configuration-and-deployment) before granting multi-user access.
Use PostgreSQL and appropriate security before external deployment. Dynamic modules must
be installed in the images and configured consistently on producer and consumer roles.

## Partial builds and targeted replacement

Run from the repository root so `.` includes the Dockerfile and package sources.
An image target is a process role, not a feature module: Python targets package the
whole `src` tree. `APP_MODULES` selects enabled features at runtime. BuildKit reuses
shared Python build/runtime layers; selecting a target does not produce a module-only
wheel or image. Only the frontend target compiles Tailwind CSS.

| Changed content | Images to rebuild |
| --- | --- |
| Jinja frontend templates | `api`; also `frontend` when Tailwind classes change |
| Frontend JS/CSS | `api` for direct serving; `frontend` for proxied assets |
| Nginx template | `frontend` |
| Flask templates or Flask-only adapter | `flask`; also `api` if mounting Flask locally in that image |
| FastAPI/WebSocket adapters | `api`; also `worker` when using FastAPI task context |
| Shared domain/task code or module contracts | Every Python role using that code, normally `api`, `flask`, `worker` |
| Migration files | `migrate` and deployed Python roles needing the new schema/code |
| Agent-only code | `agent` |
| Runtime dependencies | All Python roles |

Build one Compose service and replace only that service in an already-running stack:

```bash
./scripts/compose.sh -f compose.app.yml build frontend
./scripts/compose.sh -f compose.app.yml up -d --no-deps --force-recreate frontend
```

Build selected Python services without rebuilding the static frontend:

```bash
./scripts/compose.sh -f compose.app.yml build api worker flask
./scripts/compose.sh -f compose.app.yml up -d --no-deps --force-recreate api worker flask
```

`--no-deps` assumes Valkey, migrations and other prerequisites are already ready. Use the
full startup command for a new installation. A build alone does not replace running
containers. `restart` alone does not apply a newly built image or changed environment;
recreate the affected services. Drain running tasks before a worker replacement that
changes task contracts or tracking backend.

Additional standalone targets:

```bash
./scripts/container.sh build --target migrate -t modular-app-migrate:local .
./scripts/container.sh build --target agent -t modular-app-agent:local .
```

Standalone `docker build` tags are not automatically selected by Compose's build-only
service definitions. Build through Compose for the supplied stack, or explicitly set
service `image` values in an override when deploying separately tagged images.

For a schema release, first build the new migration image and all affected application
images, then run the migration sequence above. The image must contain the new migration;
running an old migration image cannot upgrade to a new revision.

Compose explicitly defines each service's environment. A value in `.env` reaches a
container only when referenced by the Compose file; it is not an automatic `env_file`.
For example, arbitrary `TASK_ROUTES`, custom worker names and heartbeat settings need
service environment entries or a Compose override. `EXAMPLE_TASK_QUEUE` configures the
supplied uppercase task route; `app.tasks.add` stays on the default queue unless you
add its route to all producers. `WORKER_METADATA` is set on the worker service itself.
Set `POSTGRES_PASSWORD` in `.env` because Compose validates its required interpolation,
including when preparing configuration for builds.

## Optional second worker

The `routing` profile adds `worker-routing` with only `app.tasks.reverse` on `routing-demo`.
The primary worker registers the three original tasks. See [worker routing](worker-routing.md)
for startup, capability discovery, submission and queue-isolation checks.

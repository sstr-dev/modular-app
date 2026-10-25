# Development

Python 3.14 is the minimum supported version. Install uv first; `.python-version` selects
the interpreter, which uv downloads when unavailable locally;
`PYTHON=python3.14 ./scripts/bootstrap.sh` explicitly selects the interpreter. Bash
process management requires Linux `/proc` and `fcntl`. On other supported hosts use the
individual process entry points or containers.

## Local workflow

Bootstrap uses `uv sync --locked` to create `.venv`, install locked packages and the editable project,
preserves existing `.env`, builds CSS if absent and applies migrations. Start launches Valkey,
worker, API and agent with bounded readiness checks. Newly started Python processes are
stopped if startup fails; Valkey remains available for diagnosis. PID records include
process start ticks so stale records cannot target an unrelated reused PID. Lifecycle
commands use a shared file lock to prevent overlapping start/stop operations.

```bash
./scripts/bootstrap.sh
./scripts/start.sh
./scripts/status.sh
./scripts/logs.sh api
./scripts/restart.sh
./scripts/stop.sh
```

After updates that change the schema, run `./scripts/migrate.sh` before restarting.
Bootstrap already applies migrations during initial setup.

Stop shuts down agent, API and worker, allowing a 15-second worker grace period before
forcing termination, then stops Valkey. Longer jobs may remain STARTED after a forced
stop. Volumes are retained. Optional manually started PostgreSQL is not stopped.
The container deployment gives workers a longer shutdown grace period.

Settings read `.env` as data, never shell code. Environment variables override the file.
Relative database paths assume the repository root; scripts change into it automatically.
Changing `API_PORT` requires updating `AGENT_URL` consistently. `APP_MODULES` changes
require API/worker restart; new ORM models require an explicit reviewed migration.

Separate terminals, useful on macOS and for debugging:

```bash
./scripts/compose.sh up -d valkey
uv run --locked python -m app.api.fastapi.main
uv run --locked python -m app.workers.main
uv run --locked python -m app.agents.example
# Optional separate Flask, with MOUNT_FLASK=false on the API:
uv run --locked python -m app.flask_app.main
```

See [container deployment](containers.md) for independently deployable API, Flask, worker, frontend and agent images, plus migration tooling.

## Task manager development

The frontend starts uppercase-message and addition examples and fetches task pages from the HTTP API.
WebSocket events trigger immediate refresh; polling recovers missed events. Requests that
would render outdated filters/pages are aborted. Controls are guarded server-side as well
as in the UI. User input and result strings are inserted using textContent, not HTML.

Rebuild styles after changing Tailwind classes with `uv run --locked python scripts/frontend.py`. No npm
is needed. The CLI version and download digests are pinned; cached binaries are checked
before execution. All product descriptions, documentation and interface labels are English.

## Manual checks

Run checks through `uv run --locked`; shell activation is unnecessary. Keep Redis test
instances and namespaces isolated from development task history.

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked mypy src
uv run --locked python scripts/smoke.py
# Against the separated frontend proxy:
API_PORT=8080 AGENT_URL=ws://127.0.0.1:8080/ws uv run --locked python scripts/smoke.py
```

SQL repository tests use temporary databases. API/service tests must explicitly choose
SQL tracking or supply an isolated Redis backend when exercising the new default; do not
assume the full suite is independent of external services. The smoke script
requires a running stack and deliberately creates real task history. Shell syntax can be
checked per file with `bash -n`; Shellcheck is optional. Pre-Commit is not configured.
VS Code settings select the virtualenv, Ruff and Pytest. See the debug profiles below.

### Schema checks

Use a disposable database for migration upgrade/downgrade checks. A downgrade can remove
stored data. `alembic current` reads the installed revision; `alembic check` compares the
configured schema inventory with the database. Keep `SCHEMA_MODULES` complete.

### Functional review

- Submit uppercase, addition and progress tasks; inspect result and worker attribution.
- Cancel a running progress task; verify late updates do not overwrite cancellation.
- Retry eligible tasks and confirm a new ID with the original input.
- Exercise both Redis and SQL tracking in separate configurations, including Redis expiry.
- Check active-only worker discovery, `active_only=false`, lease expiry and stored snapshots.
- Use `rpc.discover` and invoke internal handlers through `/websocket`.
- Check both static and Flask/Jinja forms, errors, pagination and progress display.
- Verify module enable/disable configuration, schema ownership and queue compatibility.

## Coding and dependency updates

[Project coding standards](coding-standards.md) use Google-style docstrings where detail
is needed, 100-character lines, Ruff and strict mypy for source code. Runtime and development
dependencies are declared in `pyproject.toml`; `uv.lock` records the resolved packages and artifact hashes.
Development tools use the default `dev` dependency group. The build backend is constrained
separately in `[tool.uv].build-constraint-dependencies`.

### Upgrade Python dependencies

Run `./scripts/check-updates.sh` to compare locked runtime and development packages
with current versions from the package index. Newer versions appear beside the locked
versions in the dependency tree. Use `--depth 1` for direct dependencies or `--no-dev`
to exclude development tools. The check refreshes metadata but changes neither `uv.lock`
nor the virtual environment. Reported versions may exceed the manifest's allowed ranges;
the check does not claim that every available upgrade is compatible.

Run `./scripts/check-updates.sh --sync` to resolve newer versions within the declared
ranges (`uv lock --upgrade`) and install them (`uv sync --locked`), including development
tools. This updates `uv.lock` and the project environment. Stop local processes first.
Use `--sync` alone, without display filters. Resolution failure stops before syncing;
if installation fails, the updated lock remains available for retrying `uv sync --locked`.
The separately pinned build backend is unchanged.

1. Review the selected packages' release notes and adjust manifest ranges only if needed.
2. Run `uv lock --upgrade-package PACKAGE` for a targeted upgrade or `uv lock --upgrade`
   to refresh all allowed versions. Review the `uv.lock` diff and commit it with any
   manifest changes. Build-backend upgrades also require updating its build constraint.
3. Stop local processes before changing their environment, then run `uv sync --locked`.
   This installs the editable project and development tools and removes obsolete packages.
   It does not run migrations or rebuild CSS. `uv run --locked` also synchronizes before
   running a command and rejects a stale lockfile rather than silently updating it.
4. Run the checks above and rebuild affected Python images. Container builds use the same
   lock with `--no-dev --no-editable`, excluding development tools and installing the
   application as a regular package.

Use `UV_PROJECT_ENVIRONMENT=/tmp/modular-app-check uv sync --locked` for an isolated
validation environment; use the same variable for subsequent `uv run --locked` commands.
The default `.venv` path remains compatible with the existing VSCodium debugger settings.
See [uv project locking](https://docs.astral.sh/uv/concepts/projects/sync/) for lock and
synchronization behavior.

### Upgrade Tailwind CSS

This repository uses the standalone Tailwind CLI,
not an npm dependency. `scripts/tailwind-lock.json` pins a release tag, download URLs and
SHA-256 digests for Linux/macOS on x64/arm64. `scripts/frontend.py` selects the host binary,
verifies it and builds `src/app/frontend/static/css/app.css` from `src/app/frontend/input.css`.

1. Select an explicit Tailwind release. Identify required changes to CSS syntax,
   utilities and browser support before updating the pinned version.
2. Obtain every supported standalone asset for that release. Verify published release
   digests when available, then calculate each downloaded file's SHA-256 with
   `sha256sum FILE` on Linux or `shasum -a 256 FILE` on macOS. A locally calculated digest
   pins the downloaded bytes; it does not independently prove their provenance.
3. Update `version`, every asset URL and its matching `sha256` in
   `scripts/tailwind-lock.json` together. Use versioned release URLs, not `latest`.
   Do not reuse checksums from another version or platform. If asset names or supported
   platforms change, update the mapping in `scripts/frontend.py` as well.
4. Adjust `input.css` and frontend class usage if required by the selected release, then
   regenerate the CSS from the repository root:

```bash
uv run --locked python scripts/frontend.py
```

The CLI is cached at `.tools/<asset-name>-<version>`. A new version gets a new cache entry;
there is no need to delete unrelated cached binaries. A checksum mismatch stops the build.
Remove only the affected cached file and investigate the release URL/digest before retrying;
do not bypass verification. Node/npm and an npm lockfile are not required for this flow.

5. Review the generated CSS and inspect forms, task tables, progress bars, worker panels,
   focus states and responsive layouts in the browser. Commit the Tailwind lock, generated
   CSS and any source/script adjustments together; do not commit downloaded executables.
6. Rebuild and replace the container frontend:

```bash
./scripts/compose.sh -f compose.app.yml build frontend
./scripts/compose.sh -f compose.app.yml up -d --no-deps --force-recreate frontend
```

For a Python image configured to serve bundled static assets, rebuild that image too so
its wheel contains the regenerated CSS. The default container API serves Jinja pages and bundled static assets.
The standalone Flask/Jinja page has its own inline CSS and does not use Tailwind.

Rollback restores the previous lock, CSS sources and generated CSS, then rebuilds/replaces
the affected image. Keep the old release's URLs and checksums together. A Tailwind-only
upgrade does not require a SQL migration or worker restart.

Application-specific CSS belongs in `src/app/frontend/static/css/custom.css`, loaded after
the generated Tailwind stylesheet. The frontend build only writes `app.css`; custom
styles are preserved across builds and version updates. Both files are packaged into
Python wheels and copied into the frontend container.

There is no automated version-update command: changing the lock and rebuilding is the
explicit update procedure. The existing script verifies SHA-256 on downloaded and cached
binaries and uses a separate cache entry for each pinned version. It does not check for
new releases or verify release provenance independently of the configured digest.

## Troubleshooting

503 on submit: check broker connectivity and inspect the task ID returned in the response.
PENDING: check worker/module configuration. STARTED after a crash: investigate side effects
before manually reconciling. SQLite locked: shorten transactions or switch to PostgreSQL.
409 on retry: only failed/cancelled records with retained input are eligible. A task can
complete between rendering a button and clicking it; refresh after a conflict.
`/health` checks process liveness, not all infrastructure dependencies.


For missing task history after configuration changes, compare `TASK_TRACKING_BACKEND`,
Redis URL and prefix across API, Flask and workers. Switching stores does not migrate
records; Redis TTL can also expire them. For tasks remaining PENDING, compare `TASK_ROUTES`
with `WORKER_QUEUES` and the worker registry's `task_types`. A newly registered plain
Celery task does not automatically appear in the tracked task manager.

New task declaration and producer examples are in [Celery](celery.md#declare-a-celery-task-directly).
Use [partial builds](containers.md#partial-builds-and-targeted-replacement) for targeted
image updates; rebuilding does not replace a running container until recreation.

## Shell script reference

The scripts manage the **local development stack**, not the services in
`compose.app.yml`. They use `uv run --locked`, so
activating the virtual environment is not required to invoke them. Bootstrap must run
first. uv, Python 3.14+, Bash and the configured container/Compose commands are required; process
management uses Linux `/proc` and `fcntl`.

Call scripts from the repository root as shown below, or use their absolute paths.
`common.sh` changes the working directory to the repository root. Scripts stop on command
errors and return a nonzero exit status; inspect the relevant logs before retrying.

| Script | Invocation | Effect |
| --- | --- | --- |
| `bootstrap.sh` | `PYTHON=python3.14 ./scripts/bootstrap.sh` | Creates `.venv`, installs locked dependencies and the editable package, creates `.env` if absent, builds missing CSS and applies migrations |
| `check-updates.sh` | `./scripts/check-updates.sh [--sync / UV_TREE_OPTIONS...]` | Checks newer versions; `--sync` updates the lock and installs compatible upgrades |
| `start.sh` | `./scripts/start.sh` | Starts local Valkey, worker, API and agent; waits for worker/API readiness and reuses already-running owned processes |
| `status.sh` | `./scripts/status.sh` | Prints managed process state and Compose status; exits nonzero if a managed Python process is absent |
| `logs.sh` | `./scripts/logs.sh [api\|worker\|agent\|valkey\|all]` | Follows the last 100 log lines; default `all` covers Python processes |
| `stop.sh` | `./scripts/stop.sh` | Stops managed agent/API/worker processes and local Valkey; retains data volumes |
| `restart.sh` | `./scripts/restart.sh` | Runs stop followed by start using current settings |
| `migrate.sh` | `./scripts/migrate.sh [ALEMBIC_ARGUMENTS...]` | Runs Alembic against the configured database; no arguments means `upgrade head` |
| `container.sh` | `./scripts/container.sh [ARGUMENTS...]` | Runs `CONTAINER_COMMAND` from configuration |
| `compose.sh` | `./scripts/compose.sh [ARGUMENTS...]` | Runs `COMPOSE_COMMAND` from configuration |
| `common.sh` | Sourced by the other scripts | Resolves the repository root and enables unbuffered Python output; not a standalone management command |

Lifecycle scripts accept `containers`, `api`, `worker` and `agent`, separated by
spaces or commas. `./scripts/start.sh containers` starts only the local Valkey
container through the configured `COMPOSE_COMMAND` (for example Podman Compose).
`./scripts/start.sh api` starts only the API; `./scripts/start.sh api, worker`
starts the worker and API. Dependencies must already be available when omitted.
The same selection works for `stop.sh`, `restart.sh` and `status.sh`.
Without arguments, these scripts retain their full-stack behavior.
Automatic migrations run only when API or worker startup is selected.
Unselected processes, including an already-running agent, are left untouched.


`logs.sh` accepts one log source; `migrate.sh` forwards its arguments to Alembic.
Flask is mounted in the local API by default. A separately started Flask process is not
managed by these scripts. Local PostgreSQL started separately is also not stopped.

### First use

```bash
PYTHON=python3.14 ./scripts/bootstrap.sh
# Edit .env for your local ports, modules, queues and tracking backend.
./scripts/start.sh
./scripts/status.sh
./scripts/logs.sh worker
```

Bootstrap downloads Python dependencies and the pinned Tailwind CLI and changes the
configured SQL schema. An existing `.env` is preserved. Ensure the configured database is
reachable before bootstrap, especially when using PostgreSQL instead of local SQLite.
Press Ctrl+C to leave log following; the application continues running.

### Logs and troubleshooting

```bash
./scripts/logs.sh       # API, worker and agent logs together
./scripts/logs.sh api
./scripts/logs.sh worker
./scripts/logs.sh agent
./scripts/logs.sh valkey
```

Python logs and process ownership records live in `.run/`. Lifecycle operations share
`.run/manager.lock`. Do not delete ownership files while their processes are running.
If startup fails, newly launched Python processes are stopped and Valkey remains available
for diagnosis. `status.sh` reports process liveness, not full end-to-end task health.

### Apply changes

```bash
./scripts/stop.sh
./scripts/migrate.sh
./scripts/start.sh
```

Use that sequence for reviewed schema changes. For configuration or Python changes without
schema changes, use `./scripts/restart.sh`. Rebuild static CSS separately when needed with
`uv run --locked python scripts/frontend.py`. A restart synchronizes locked dependencies but does not rebuild
container images. `AUTO_MIGRATE=true` makes local startup apply migrations; the default is
false. Stop/restart can interrupt longer jobs, so allow required work to finish first.

### Migration arguments

```bash
./scripts/migrate.sh current
./scripts/migrate.sh history
./scripts/migrate.sh revision --autogenerate -m "Add module table"
# Review the generated migration before applying it.
./scripts/migrate.sh upgrade head
```

These commands use `DATABASE_URL` and `SCHEMA_MODULES` from configuration. Running
`./scripts/migrate.sh` without arguments is equivalent to the last command. A deliberate
rollback uses `./scripts/migrate.sh downgrade -1` only after reviewing data loss and backups.


## VS Code debugging

Open the repository root, install the Python and Python Debugger extensions, then choose
a configuration in **Run and Debug** and press F5. `.vscode/launch.json` explicitly uses
`.venv/bin/python`, the repository working directory and `.env`. Bootstrap the environment
first. Profiles start application processes only; they do not start infrastructure or run
migrations. Start Valkey with `./scripts/compose.sh up -d valkey` and apply required SQL
migrations separately. Stop shell-managed processes before launching profiles on the same
ports or queues; do not run `start.sh` alongside an equivalent debug compound.

| Profile | Purpose |
| --- | --- |
| FastAPI | HTTP, WebSocket and optionally mounted Flask using `.env` |
| Flask (standalone) | Flask/Jinja on its configured port; forwarded-prefix trust disabled |
| Example Agent | Agent using `AGENT_URL` and other `.env` values |
| Worker (.env configuration) | Configured task set, queues, concurrency and application context |
| FastAPI (routing demo) | Port 8000, mounted Flask/static frontend, explicit routes for all four tasks |
| Worker (primary routing demo) | Three original tasks, `celery` queue, one execution process |
| Worker (second routing demo) | Reverse task only, `routing-demo` queue, one execution process |
| Alembic (current revision) | Inspect installed schema revision without applying migrations |

The **Local API + worker + agent (.env)** compound starts the regular profiles together.
The **Routing demo (API + two workers)** compound supplies matching task routes and distinct
worker names. Its FastAPI profile also passes that configuration to mounted Flask. All
processes inherit the same tracking/broker settings from `.env`; demo overrides control
only modules, routing and the documented profile-specific settings. Stop other consumers
of these queues to make worker attribution unambiguous. A compound starts processes
concurrently; it does not impose readiness order. Agent reconnect behavior handles API
startup delays. Stopping a compound stops its debug processes, not Valkey.

Worker profiles set `subProcess=true` because task bodies execute in Celery prefork
children. Put task breakpoints in `modules/tasks/execution.py` or its worker adapters.
A paused process can delay heartbeat/events and requests; account for configured timeouts.
FastAPI/Flask profiles enable Jinja debugging. Profiles use the project's real entry points,
not a different Flask development server or an alternate Celery application.

The debug profiles target the local Unix-style virtual environment.

### Automatic Tailwind rebuilds during development

Run `uv run --locked python scripts/frontend.py --watch` from the repository root in a separate
terminal. Leave it running while editing templates or frontend JavaScript; stop it with
Ctrl+C. New utility classes regenerate `static/css/app.css` automatically. Reload the browser
to see changes. Normal builds, bootstrap, and containers still use the one-shot command.
No development watcher is started by the API or worker processes.

Tailwind has no complete static stylesheet covering all possible classes: arbitrary values
and variants are generated from source. The watcher removes manual rebuild steps, but the
output CSS still changes when utilities change. Source scanning covers shared templates,
module HTML/JavaScript and static JavaScript. Write full class names rather than assembling
fragments at runtime. Keep custom CSS in `static/css/custom.css`; it is served directly and does
not need Tailwind compilation. Version updates continue to use the pinned-lock procedure.

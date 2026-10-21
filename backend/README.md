# FastAPI Backend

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
uv run --locked fastapi dev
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
`service-account.localhost`. Changing this setting affects newly created service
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


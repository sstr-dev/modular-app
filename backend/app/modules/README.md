# Domain modules

The active backend registers these domain routers through `app/api/main.py`, with
common foundations in `app/core/`. Alembic and initial-user creation use the same
domain models.

## Ownership

- `auth`: login, bearer/API-key dependencies, JWT configuration and password recovery.
- `users`: user administration, signup, profiles and service-account creation.
- `rbac`: roles and permissions, combined through `rbac/router.py`.
- `api_keys`: API-key lifecycle, validation and orphaned-account cleanup.
- `items`: item operations with reusable ownership validation.
- `audit`: persistent audit events, queries and timestamp serialization.
- `apps`: browser-app catalog, release jobs, scoped launches, user menus and audit integration.
- `workers`: expiring Redis worker/task metadata, superuser monitoring and live events.
- `notifications`: template rendering, SMTP delivery and explicit Celery registration.
- `registry.py`: explicit domain model registration.
- `app/core/`: configuration, Pydantic/ORM bases, database lifecycle, session
  dependencies, password hashing, UTC timestamp helpers (`core/datetime.py`),
  expected domain errors and common response contracts.

Each domain owns its concrete Pydantic schemas and ORM models. There are no imports
from the legacy `app.models`, `app.crud` or `app.api` packages. Common foundations
are imported from `app.core`. The ORM base has a separate SQLAlchemy registry
and metadata, allowing old and new models to coexist without duplicate table registration. Existing table names,
columns and foreign keys are retained, including plural legacy RBAC table names;
model registration itself does not change the database schema. Do not mix old and new mapped
instances in a domain session.

## Services and HTTP

Services receive explicit sessions, users and client IPs. They return ORM rows or
plain response data; HTTP adapters validate and serialize responses once. Expected
domain errors are translated into HTTP errors by adapters. Cross-domain calls name
the owning module explicitly. Shared commit handling rolls back conflicting writes;
workflows with dedicated recovery keep their own transaction handling.

HTTP adapters use Annotated dependencies, bounded pagination, authorization checks
and documented error responses. Worker callers must establish their own trusted
authorization boundary before calling services. Blocking password operations,
template loading/rendering and SMTP delivery run off async request loops.

## Configuration

Users settings expose `SERVICE_ACCOUNT_DOMAIN` (default: `service-account.localhost`). New service
accounts receive `apikey-<random-id>@<domain>` addresses. Existing accounts retain
their addresses. These internal identifiers are accepted in service-account
responses; normal user input still requires a valid email address.

Auth, users, notifications and audit each define their own cached BaseSettings class.
Database and HTTP configuration are owned by `app.core.config.DatabaseSettings`
and `AppSettings`, with cached getters. Domain settings inherit its `ModuleSettings`
base directly from `app.core.config`. Existing environment variable names are
retained; settings load the repository `.env` with environment
variables taking precedence. Auth, database and mail settings are loaded when used;
HTTP settings are loaded when the authentication adapter builds its OAuth2 scheme,
not through the legacy global settings singleton. Auth rejects an empty/default
secret; SMTP credentials are represented as SecretStr. Reset-token expiry belongs
to auth and is passed explicitly to the notification renderer.

## Application integration

The application lifespan enters `core.database.database_scope(config)` and
assigns the yielded session factory to `app.state.module_session_factory`. The scope
loads domain models, configures their relationships and disposes its engine when
closed. It does not create tables or run migrations. Request dependencies open and
close their own sessions. Workers must enter their own scope inside the worker
process and owning event loop, without inheriting engines across prefork children.

`app/api/main.py` registers each domain router once, including the combined RBAC
router. It also retains the standalone healthcheck and enables private routes only
in development. `main.py` exposes documentation only in development and test
and optionally serves the frontend after registering the API.

Alembic's `env.py` calls `load_models()` and uses `app.core.models.mapper_registry.metadata`
with `get_database_settings()`. Add domains with ORM tables to `modules/registry.py`;
Pydantic-only domains need no registration. Migration revisions remain under
`backend/alembic/versions/`. No migrations were executed during this refactor.

## Initial administrator

`python -m app.initial_data`, run from `backend/`, opens its own database scope and
calls `users/bootstrap.py`. Apply database migrations first. `BootstrapSettings`
in `users/config.py` contains `FIRST_SUPERUSER`, `FIRST_SUPERUSER_PASSWORD`,
`FIRST_SUPERUSER_PASSWORD_FILE` and `FIRST_SUPERUSER_DISPLAY_NAME` (default:
`Administrator`). Bootstrap configuration is loaded only by this command.

The password file takes precedence over the password environment variable; a final
line ending is removed. New accounts require a non-default password of 8–128
characters. The command creates a superuser only if the configured email is absent;
existing accounts and passwords are left unchanged. It does not create tables.

## Background work

Notifications exposes `register_tasks(celery_app)` for explicit registration with a
configured worker. Its SMTP task validates its payload and has no automatic retries,
because SMTP acceptance can be ambiguous after connection loss. Existing HTTP mail
workflows still await delivery; audit writes remain in the calling workflow.
Templates continue to load from `app/email-templates/`.


## Notes

`notes` provides SQL-backed private and shared notes with title, text, tags, search
and pagination. `notes:read` permits reading owned private notes and shared notes;
`notes:write` permits creating notes and editing visible notes. Only the creator
can change visibility or delete a note (`notes:delete`).


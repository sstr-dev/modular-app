# Domain modules

[Backend reference](../../README.md) · [Plugins and modules](../../../docs/development/plugins.md#adding-a-domain-module)

Each folder under `app/modules/` is one domain with its own routers, Pydantic
schemas, ORM models and services. Routers are registered once in
`app/api/main.py`; shared foundations live in `app/core/`. Start a new domain
from [`_blueprint/`](_blueprint/README.md).

## Ownership

| Module | Owns |
| --- | --- |
| `auth` | Password login, bearer/API-key dependencies, JWT, password recovery, OIDC providers and identity links ([Authentication](../../../docs/guide/authentication.md)) |
| `users` | User administration, signup, profiles, service accounts, initial administrator (`bootstrap.py`) |
| `rbac` | Roles and permissions; `require_permission("module:action")` |
| `api_keys` | API-key lifecycle, validation, cleanup of orphaned service accounts |
| `audit` | Persistent audit entries (`write_audit_log`), queries, timestamp serialization |
| `app_settings` | App settings page: general values and registered settings `Section`s (`sections.py`) |
| `notifications` | Email templates and SMTP, Pushover and Home Assistant channels, the event dispatcher ([Notifications](../../../docs/guide/notifications.md)) |
| `apps` | Browser-app catalog, release jobs, scoped launches, user menus |
| `maintenance` | Recurring maintenance tasks of printers and assets, due state, hourly reminders ([Maintenance](../../../docs/guide/maintenance.md)) |
| `notes` | Private and shared notes |
| `datastore` | Namespaced JSON values for modules and plugins |
| `layouts` | Saved graph positions per view (`/graph-layouts`, stored in the datastore), optional via the *Graphs* settings section |
| `plugins` | Plugin manager, loader, user plugin directory ([Plugins](../../../docs/development/plugins.md)) |
| `jobs` | Persistent jobs, event rules, schedules, webhooks, cleanup ([Jobs](../../../docs/guide/jobs.md)) |
| `workers` | Expiring Redis worker/task metadata, superuser monitoring, live events |
| `agents` | Agent identities, enrollment, configuration, commands, WebSocket, receive buffer ([Agents](../../../docs/guide/agents.md)) |
| `devices` | LAN devices (spool station): pairing, device tokens, heartbeats, signed requests, firmware ([Devices](../../../docs/guide/devices.md)) |
| `printers` | Print farm: printers, live state, recorded prints, files, filament, inventory, NFC, costs/energy, cameras; subpackages are described in its `__init__.py` |
| `production` | Projects, parts, dispatches, dispatch runner and schedule projection ([Production](../../../docs/guide/production.md)) |
| `assets` | Asset management: locations, people, companies, asset types with custom fields (`fields.py`), models, assets, lifecycle (`lifecycle.py`) and history ([Assets](../../../docs/guide/assets.md)) |
| `registry.py` | Explicit model loading for every domain with ORM tables |

`app/core/` holds configuration (`ModuleSettings`, `AppSettings`,
`DatabaseSettings`, `EncryptionSettings`), ORM/Pydantic bases, the database
lifecycle and session dependencies, security and password hashing, encryption,
blob storage (`core/storage`), CSV/Excel export and import helpers
(`core/tabular.py`), the local event bus and the domain event
registry (`domain_events.EVENTS`), UTC helpers (`core/datetime.py`) and
`DomainError`.

Each domain owns its concrete schemas and models; cross-domain calls import
the owning module explicitly (local imports where a cycle would occur). Some
older tables keep plural names (RBAC, `module_settings`); new tables use
singular names.

## Services and HTTP

Services receive explicit sessions, users/actors and client IPs, and return ORM
rows or plain data; routers validate the response once through
`response_model`. Expected failures raise `app.core.exceptions.DomainError`; the
global `domain_error_handler` (registered in `main.py`) answers with
`{"detail"}`, so routers do not translate it. Shared commit handling rolls back
conflicting writes; workflows with their own recovery keep their transaction
handling.

Routers use `Annotated` dependencies, bounded pagination, permission checks and
documented error responses. Worker callers establish their own authorization
boundary before calling services. Blocking work (password hashing, template
rendering, SMTP) runs in a thread, off the event loop.

## Configuration

Each domain with environment settings has a `config.py` with a `ModuleSettings`
subclass and a cached getter; there is no global settings object. Settings read
the repository `.env`, process variables win, and empty values are ignored.
Settings that should be editable in the UI are registered as a `Section` in
`app_settings/sections.py` (modules listed in `SECTION_MODULES`); environment
values then win over stored ones and `SecretStr` fields are stored encrypted
with `DB_ENC_KEY`. All variables and defaults are in the
[settings reference](../../../docs/reference/settings.md).

New service accounts get `apikey-<random>@<SERVICE_ACCOUNT_DOMAIN>` addresses
(default `service-account.internal`); existing addresses stay unchanged. These
internal addresses are accepted in service-account responses; normal user input
still requires a valid email address.

## Application integration

The lifespan in `main.py` enters `core.database.database_scope()` and stores the
session factory in `app.state.module_session_factory`. The scope loads the
domain models, configures their relationships and disposes the engine when
closed; it neither creates tables nor runs migrations. Request dependencies open
and close their own sessions. The lifespan also starts the plugin manager, binds
the domain events to job rules and starts the background loops (notifications,
production runner, automatic switch-off, usage retries, offline watch, camera
capture). Workers enter their own scope inside the worker process and event
loop, never inheriting engines across prefork children.

Alembic's `env.py` calls `load_models()` and uses
`app.core.models.mapper_registry.metadata` with `get_database_settings()`. Add
every domain with ORM tables to `registry.py`; Pydantic-only domains need no
registration. Migrations live under `backend/alembic/versions/` (see the
[backend reference](../../README.md#migrations)).

`python -m app.initial_data` (from `backend/`, after migrations) creates the
first superuser through `users/bootstrap.py` and seeds the OIDC provider through
`auth/bootstrap.py`; details in the
[backend reference](../../README.md#initial-administrator).

## Background work

Recurring or retryable work goes to Celery tasks (`tasks.py` per domain,
registered explicitly in `app/workers/celery_app.py`); short work inside the API
process uses background loops or tasks that are restart-safe through persisted
state. `notifications/tasks.py` exposes `register_tasks(celery_app)` for an SMTP
task, which the default worker does not register; it has no automatic retries,
because SMTP acceptance is ambiguous after a lost connection. Account emails
(password recovery) are sent from the request in a thread. Templates load from
`app/email-templates/`.

External systems (Home Assistant, later Paperless, NetBox, …) live outside the
modules in `app/integrations/` (one package per system, capabilities in
`contracts.py`).

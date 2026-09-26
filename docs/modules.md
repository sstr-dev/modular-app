# Modules

## Startup contract

`APP_MODULES` is a JSON array of installed Python import paths. The default is
`["app.modules.tasks.module"]`. Each path exports `create_module(role)` and returns a
`Module` descriptor with a unique name, optional API router, optional worker-registration
hook, optional Flask blueprint, required module names, and a tuple of SQLAlchemy model classes.

The four roles are `api`, `flask`, `worker` and `metadata`. A module may import its API adapter
only in the API role, and its Celery adapter only in the worker role. This avoids
constructing irrelevant adapters in a process. HTTP applications load modules at startup.
Optional Celery application contexts also construct an application per task. A restart applies configuration changes; hot reload is not implemented.

Duplicate paths/names, invalid import paths, missing factories and invalid descriptors
fail startup. Import/factory exceptions remain visible. Module paths are trusted operator
configuration and execute installed Python code. They are never accepted from HTTP clients.
External modules must be installed in the environment or packaged into the image first;
the loader does not download plugins.

## API and worker hooks

API descriptors expose an `APIRouter`; registration checks all names before adding routes.
Worker descriptors expose `register_worker(celery_application, settings)`. Register tasks
with explicit stable names and `shared=False` to prevent application-global registrations
from leaking into workers that disabled the module.

The default tasks module separates domain contracts, models, repository, service,
execution, schemas, HTTP adapter and worker adapter. The generic worker entry point
contains no task-specific registration. A new module does not require editing that entry point.

## Schema ownership

`SCHEMA_MODULES` is a separate JSON array of all schema-owning modules. Alembic loads those
factories in the metadata role and verifies every declared model uses the shared `Base`.
`DatabaseRegistry` copies only declared tables into migration metadata and provides model
lookup and ownership mappings. Missing foreign-key tables and duplicate registrations fail.
Keep schema-owning modules installed and listed even when runtime functionality is disabled.
Otherwise autogeneration in a clean process may propose unwanted drops. Always review it.
SQLAlchemy metadata is process-local and imports remain cached; use a fresh process for
schema tooling when changing module configuration.

`APP_MODULES=[]` disables feature routes and worker tasks; health/status and WebSockets
remain core services. Schema registration is deliberately unaffected. There is no dynamic
unloading of ORM classes or schema modification during application startup.

See [operations](operations.md) for Flask/Jinja, queue routing and execution contexts.

## Constraints to account for

- `requires` validates configured names only; it does not resolve dependency ordering,
  detect cycles or inject services.
- Core worker snapshot metadata is always registered, even when persistence is disabled.
- Role factories are not lifecycle hooks; custom long-lived resources require explicit
  application/container composition and cleanup.
- `APP_MODULES` selects runtime features, not image contents. Python image targets package
  the same source tree; a partial build selects process images rather than module packages.
- Celery registration and task-manager integration are separate. See
  [adding tracked types](celery.md#add-another-tracked-task-type).
- HTTP route opt-in requires an explicit internal WebSocket handler; RPC does not invoke
  HTTP middleware or dependencies. Flask registers its own blueprint separately.
- Disabling runtime modules does not remove stored state or queued tasks. Keep schema
  owners installed and drain affected queues before changing worker capabilities.

# Domain Blueprint

Copy this folder to `backend/app/modules/<domain>/`. `_blueprint` remains a
template and is not registered as an API router or Celery task. Conventions:
[domain modules](../README.md) and [backend reference](../../../README.md).

1. Replace `blueprint`, `Blueprint`, and `BLUEPRINT_` with the domain name.
2. Remove unused files. `models.py`, `config.py`, `dependencies.py`,
   `exceptions.py` and `tasks.py` are optional; the template creates no tables,
   routes or tasks.
3. Implement business logic in `service.py`; routers and tasks call it with
   explicit resources (session, actor). Place Pydantic contracts in `schemas.py`
   (`core.schemas.Schema`) and ORM tables in `models.py` (`core.models.ORMModel`).
4. Reuse `SessionDep` from `app/core/dependencies.py`, `CurrentUser` from
   `app/modules/auth/dependencies.py` and `require_permission("<domain>:<action>")`
   from `app/modules/rbac/dependencies.py`, as `Annotated` dependencies.
5. Raise `app.core.exceptions.DomainError(status_code=, detail=)` for expected
   failures; the global handler answers HTTP requests, so routers do not catch it.
   Domain-specific subclasses are optional.
6. Register the router in `app/api/main.py` (printer routers in
   `app/modules/printers/routes.py`). Set `response_model`, `status_code`,
   `summary`, a docstring and documented error responses; then regenerate the
   frontend client (`bash scripts/generate-client.sh`).
7. Tables: register the module in `app/modules/registry.py` and add an Alembic
   revision (batch mode, with `downgrade`; see
   [Migrations](../../../README.md#migrations)).
8. Celery tasks: add `register_tasks(application)` in `tasks.py` and call it from
   `app/workers/celery_app.py`. Tasks open their own `database_scope`.
9. Settings: `config.py` derives from `ModuleSettings` with a cached getter;
   values editable in the UI are a `Section` in `app_settings/sections.py`.
10. Add domain tests under `backend/tests/modules/<domain>/` (the `client`
    fixture, real SQLite database, fakes only for external services).

The template does not instantiate settings or open connections during import.

# Domain Blueprint

Copy this folder to `backend/app/modules/<domain>/`. `_blueprint` remains a
template and is not registered as an API router or Celery task.

1. Replace `blueprint`, `Blueprint`, and `BLUEPRINT_` with the domain name.
2. Remove unused files. `models.py`, `config.py`, and `tasks.py` are optional;
   the template creates no tables or jobs.
3. Implement business logic in `service.py`; routers and tasks call it with
   explicit resources. Place Pydantic contracts in `schemas.py` and ORM tables
   in `models.py`.
4. Reuse authentication from `app/modules/auth/dependencies.py` and sessions from
   `app/core/dependencies.py`. Define access rules explicitly. Register
   the router when application integration is authorized.
5. Use `app.core.models.ORMModel` for tables and register their module
   in `app/modules/registry.py`. Use `core.schemas.Schema` for Pydantic
   contracts. Obtain separate approval for schema and Alembic integration changes.
6. Register Celery tasks explicitly once worker configuration is available.
   Business logic stays in the domain; worker infrastructure lives in `app/workers/`.
7. Add domain tests under `backend/tests/modules/<domain>/`.

Instantiate settings when needed and declare required values explicitly.
Settings inherit repository `.env` loading from `app.core.config.ModuleSettings`.
The template does not instantiate settings or open connections during import.

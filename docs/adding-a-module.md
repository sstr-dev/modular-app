# Adding a module

## Package and role factory

Create an installed package at `src/app/modules/<name>/` with `__init__.py` and a
`module.py` exporting `create_module(role)`. Keep domain behavior, transport adapters and
persistence separate. The following template assumes the referenced adapter/model files
have also been implemented:

```python
from app.modules.registry import Module, ModuleRole
from app.modules.printers.models import PrinterRecord


def create_module(role: ModuleRole) -> Module:
    common = {"name": "printers", "models": (PrinterRecord,), "requires": ()}
    if role == "api":
        from app.modules.printers.api import create_router

        return Module(**common, router=create_router())
    if role == "flask":
        from app.modules.printers.flask import create_blueprint

        return Module(**common, blueprint=create_blueprint())
    if role == "worker":
        from app.modules.printers.worker import register_worker

        return Module(**common, register_worker=register_worker)
    return Module(**common)
```

Declare models in every role, including metadata; omit `models` for a module without SQL
tables. Models inherit `app.core.database.base.Base`. Import transport-specific adapters
only inside their role branch. Factories should describe registrations, not start clients,
threads, migrations or background consumers. They may be called again for task contexts.

```dotenv
APP_MODULES=["app.modules.tasks.module","app.modules.printers.module"]
SCHEMA_MODULES=["app.modules.tasks.module","app.modules.printers.module"]
```

`requires=("tasks",)` checks that a module named `tasks` is configured. It does not sort
factories, initialize dependencies or detect dependency cycles. Avoid ordering-dependent
factory side effects. Module paths are trusted deployment input, never request values.
External packages must already be installed in the image or virtual environment.

## Tasks, HTTP and WebSockets

A worker hook accepts `(application, settings)` and registers tasks on that application.
[Celery declaration and usage](celery.md#declare-a-celery-task-directly) shows direct
decorators, ordinary Celery producers and the tracked task-manager path. These are distinct:
registering a new Celery function does not automatically add tracking models or UI forms.

Return a FastAPI router and/or Flask blueprint to expose module services. Do not assume
a FastAPI route is also available in Flask. Supply Jinja template folders and add their
files to setuptools package data when creating module-owned templates.

To expose a function over WebSockets, set `x-websocket-method` in the FastAPI route's
`openapi_extra` and attach `@websocket_handler(ParamsModel, handler)` beneath the route
decorator. The internal async handler calls application services directly. Include access
checks in shared services or the handler; HTTP-only dependencies do not execute for RPC.
`rpc.discover` publishes registered methods and input schemas after startup. See the
[WebSocket contract](websockets.md#json-rpc-function-calls).

The `Module` descriptor registers adapters and models, not arbitrary service singletons.
For custom long-lived services, explicitly extend application composition/lifespan and its
container. There is currently no generic module startup/shutdown hook. Do not store
request sessions or loop-bound clients in import-time globals.

## Schema and deployment

1. Keep schema-owning packages in `SCHEMA_MODULES` even when disabling runtime features.
2. For model changes, generate `alembic revision --autogenerate -m "Add printer records"`.
3. Review schema/data operations, then apply `alembic upgrade head` once before consumers.
4. Rebuild affected images and recreate API, Flask and worker processes using that module.
5. Keep producers' task routes and consumers' registered handlers/queues compatible.

No migration is needed for a module without schema changes. No entry-point edits are
needed merely to add a router, blueprint or Celery registration hook. Adding custom
lifespan services or extending the built-in tracked-task union does require explicit code
changes. Disabling a module does not purge queued messages, SQL records or Redis history;
drain its queue before removing its workers. There is no automatic task/schema discovery
beyond configured factories, hot reload or plugin download.

See [modules](modules.md), [operations](operations.md) and
[partial builds](containers.md#partial-builds-and-targeted-replacement).

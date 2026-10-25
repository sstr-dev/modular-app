# Adding a module

## Your first module

Complete the [local setup](../../../README.md#get-started) first. Run the following commands
from the repository root with the virtual environment active. This tutorial adds a
small HTTP endpoint without new dependencies or database tables.

Create the package:

```bash
mkdir -p src/app/modules/hello
touch src/app/modules/hello/__init__.py
```

Save this as `src/app/modules/hello/module.py`:

```python
from fastapi import APIRouter

from app.modules.registry import Module, ModuleRole


def create_module(role: ModuleRole) -> Module:
    if role != "api":
        return Module(name="hello")

    router = APIRouter(prefix="/api/v1/hello", tags=["hello"])

    @router.get("")
    async def hello() -> dict[str, str]:
        return {"message": "Hello from your module"}

    return Module(name="hello", router=router)
```

In `.env`, append `app.modules.hello.module` to your existing `APP_MODULES` array.
For the default module set, the complete value is:

```dotenv
APP_MODULES=["app.modules.tasks.module","app.modules.webapps.module","app.modules.notes.module","app.modules.hello.module"]
```

Restart with `./scripts/restart.sh`, then open
<http://127.0.0.1:8000/api/v1/hello>. Use your configured API port if different.
The response is `{"message":"Hello from your module"}`; the endpoint also appears in
API documentation at `/docs`. No `SCHEMA_MODULES` change or migration is needed.
To remove the tutorial module, remove its import path from `APP_MODULES` and restart.

For persistence without new tables, use the [DataStore helpers](datastore.md).
The built-in `src/app/modules/notes/` package demonstrates a complete DataStore-backed
API and frontend. Continue below for role-specific adapters and schema ownership.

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
External packages must be installed or mounted in a Python search directory. See
[Docker and Kubernetes mounts](modules.md#external-modules-in-docker-and-kubernetes)
for import paths, dependencies and deployment configuration.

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

## Frontend pages and assets

Register `FrontendPage` descriptors through `Module.frontend_pages` in the API role.
Each descriptor points to a Jinja template; extend `index.html` to reuse the shared
layout. See [frontend registration](modules.md#modular-fastapi-frontend) for fields
and template blocks.

For public files, set `Module.static_dir` to `Path(__file__).resolve().parent / "static"`
and create that directory alongside `module.py`. Organize assets under `css/`, `js/`,
`images/` and `fonts/` as needed. With `SERVE_FRONTEND=true`, the API serves these files
at `/module-assets/<module-name>/`; no additional static routes are needed.
Templates use `module_assets["<module-name>"]` as the base URL and explicitly reference
the desired files. Keep templates and configuration outside the public directory.

Include templates and assets in package data for installed distributions, or alongside
the mounted module. See [module static assets](modules.md#module-static-assets) for
proxy behavior, validation and Tailwind build requirements.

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

See [modules](modules.md), [operations](../operations.md) and
[partial builds](containers.md#partial-builds-and-targeted-replacement).

### Shared browser events

Pages extending the shared frontend template have `window.appEvents` available
before their module scripts. `subscribe(eventName, handler)` delivers the event
payload to the handler and returns an unsubscribe function. `onState(handler)`
reports the current connection state immediately and on changes, and also returns
an unsubscribe function. Call these cleanup functions when removing a component.

The first subscription opens one shared `/ws` connection per document. States are
`disconnected`, `connecting`, `connected`, `reconnecting`, and `unauthorized`.
Reconnects use exponential backoff up to 30 seconds. A policy rejection (1008)
stops retries; sign in again and reload the page. Page suspension closes the socket;
restoring a cached page reconnects it. Removing all subscriptions closes it too.

Currently the server publishes `task.changed`. The task UI uses this subscription
and retains polling as a fallback. Refresh authoritative API data on `connected`:
events missed during disconnection are not replayed. Event handlers are isolated
so one failing module does not prevent delivery to others.

Subscriptions only select events already authorized by the server. Adding a new
server event requires its payload definition and recipient permission checks;
subscribing to a name does not grant access or enable client-side publishing.
Standalone extension templates must load `/static/js/events.js` before their
module scripts. No additional connection or SSE transport is needed.

### Reusable dropdown behavior

The shared template loads `dropdowns.js`. Mark a native `details` element with
`data-dropdown` and provide a direct `summary` child. Native HTML handles opening
and closing; Escape closes the nearest open dropdown and returns focus to its summary.
Escape is consumed so nested dropdowns do not also close their parent or the sidebar.

Add `data-dropdown-close-outside` for menus that should close on outside clicks.
Leave it off for persistent navigation groups. Event delegation supports multiple,
nested and dynamically inserted dropdowns without initialization calls. Component
styling and actions such as logout remain separate from this shared behavior.

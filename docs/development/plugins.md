# Developing plugins and modules

[Documentation](../README.md) · [Events](../reference/events.md) · [Jobs](../guide/jobs.md) · [Settings](../reference/settings.md)

## Using plugins

Open **Administration → Plugins** (`/plugins`) as a superuser. Packages may be built in,
placed in the user plugin directory, or uploaded as ZIP files. A new plugin starts
disabled. Save its configuration, start it, and check its actual status: `running`,
`disabled`, or `error`. `enabled` describes desired state and does not guarantee
successful startup. Configuration changes restart active instances; repeated
successful start/stop operations are idempotent.

**Activity Bridge** is already included as a disabled example integration. Once
enabled, login, app creation, API-key creation, and user changes produce snapshots
under **Datastore → plugin.activity_bridge**. Startup/shutdown snapshots appear only
on a subsequent application startup/shutdown, not retroactively. Data survives
plugin stop. This is not a complete audit history.

## User plugin directory and installation

`PLUGINS_DIR` defaults to `./data/plugins`, or `backend/data/plugins` when starting
from `backend/`. The Plugins page shows the resolved path and import failures.
`GET /api/v1/plugins/settings` exposes the same information. Configure the path
through the environment, not the management API.

Each package lives in a subdirectory named after its plugin ID. It must contain
`plugin.json` and `__init__.py`; the latter exports the plugin class as `Plugin`.
Relative imports are supported. The JSON manifest and class manifest must match.
Plugin IDs start with a lowercase letter, contain only lowercase letters, digits,
`_`, or `-`, and are at most 64 characters long.

ZIP uploads contain the package directly or inside a single parent directory.
Limits: 20 MiB upload, 100 MiB extracted, and 1000 entries. Symlinks, path traversal,
and bytecode are rejected; existing IDs are not overwritten (409). Install Python
dependencies through the normal deployment/lockfile workflow. The plugin manager
does not run a package manager. Uploaded plugins are trusted backend code, not an
isolated sandbox.

Each **API process** checks package files and desired database state every five
seconds. New/changed/removed packages are registered, reloaded, or stopped. Publish
package changes atomically, not file by file inside a running package. All API
replicas must see the same package version. Changing the directory path requires
a restart; changing packages inside it normally does not. Celery workers do not
automatically scan this directory.

## Creating a plugin

Use [Activity Bridge](../../backend/app/modules/plugins/examples/activity_bridge.py)
and the [plugin contract](../../backend/app/modules/plugins/base.py) as concrete references.

1. Choose a package and unique ID; for a user plugin, create the structure above.
2. Define `PluginManifest` from `app.modules.plugins.schemas` with `id`, `name`,
   `version`, and an optional description. Other optional fields are `author`,
   `homepage`, `license`, `app_id`, and `permission`. Put the same values in the JSON manifest.
3. Derive a Pydantic configuration from `PluginConfig` and assign it to `config_model`.
   Extra fields are rejected by default; required values must be configured before
   startup. Configuration is JSON in SQL and readable by superusers, not a secret vault.
4. Subclass `app.modules.plugins.base.Plugin`. `async start(context, config)`
   validates/adopts configuration, opens required resources, and registers local
   event subscriptions. Do not open connections or background loops during import.
5. `async stop()` must work after partially failed startup. Cancel **and await**
   owned tasks, close clients, and undo registrations. Close resources only if they
   were created; stop must be repeatable. Startup and shutdown each have a ten-second timeout.
6. Optionally provide an `APIRouter` as `router`. Keep domain logic outside routes;
   enforce permissions and object ownership in the relevant functions.
7. Export a user package's class as `Plugin`. For a built-in plugin, instead add the
   class to `app.modules.plugins.registry.INSTALLED_PLUGINS`; deploy/restart the backend.
8. Test startup, valid/invalid configuration, repeated start/stop, partial failures,
   subscription cleanup, and multi-process behavior. Tests belong under
   `backend/tests/modules/plugins/`.

A failed stop retains the instance for another cleanup attempt; it is not simply
replaced by a second running instance. Hooks run once **per API process**, not once
globally. Use jobs for external/durable work.

## Context and data

| `PluginContext` | Usage / ownership |
| --- | --- |
| `id`, `namespace` | Namespace `plugin.<id>` is created on startup |
| `datastore` | JSON values without a dedicated table; explicitly coordinate shared namespaces |
| `session_factory` | Open/close your own short-lived async sessions; the app owns the factory |
| `events` | Plugin event scope; the manager removes subscriptions on stop/failure |
| `bind_job_rules(event)` | Makes a registered event selectable for [event rules](../guide/jobs.md#webhooks-and-event-rules); released on stop/failure |

The [DataStore](../../backend/app/modules/datastore/service.py) provides
`register_namespace`, `list_namespaces`, `get_namespace`, `get_item`, `set_item`,
`delete_item`, and `delete_namespace`. `set_item(namespace, key, value)` stores JSON;
multiple processes may overwrite the same key. Handle missing namespaces/keys and
deletion according to the service contract. Do not store ORM instances, sessions,
`callerobject`, or secrets as activity snapshots.

Use a dedicated model and migration for relationships, constraints, and structured
queries. Loading a plugin dynamically does not create tables.

## Plugin API and frontend

Management under `/api/v1/plugins/` is superuser-only. `/{id}/start`, `/{id}/stop`,
`/{id}/config`, and `/{id}/navigation` manage lifecycle, configuration, and navigation.
Uploads use `/api/v1/plugins/install`. Plugin routers are mounted on discovery under
`/api/v1/plugin-api/<id>` and updated on removal; routes are blocked while the local
instance is not running.

Routes without an explicit access declaration require a superuser.
`manifest.permission` controls navigation visibility, not endpoint authorization.
Fine-grained object rules remain the plugin's responsibility.
Regenerate the frontend client for statically consumed API contracts.

`manifest.app_id` links an existing browser app. **Show in navigation** displays it
under **Plugin apps** when the plugin is running, the app is ready/enabled, and the
user has both plugin and app permissions. Native React extensions require a build;
the manager does not load React bundles dynamically.

## Adding a domain module

For integrated domain features, copy the [blueprint](../../backend/app/modules/_blueprint/README.md)
to `backend/app/modules/<domain>/` and remove unused files. The current
[module reference](../../backend/app/modules/README.md) describes services, schemas,
routers, and resource ownership.

- Register routers in `app/api/main.py` (printer routers go into
  `app/modules/printers/routes.py`); reuse authentication, permissions, and session
  dependencies.
- Derive ORM classes from `app.core.models.ORMModel`; load the domain through
  `app/modules/registry.py`. Generate, review, and apply an Alembic revision.
- Derive settings from `ModuleSettings`; do not open infrastructure during import.
  Settings that should be editable on the App settings page are registered as a
  `Section` in `app/modules/app_settings/sections.py` (no own settings table).
- Add domain tests under `backend/tests/modules/<domain>/`; include migration checks.
- Add React routes and navigation; reuse shared tables, detail panels, and forms.
  Regenerate the OpenAPI client; do not edit generated files manually.

[New job handlers and worker tasks](../guide/jobs.md#new-handlers-and-worker-tasks) and
[events and cleanup](../reference/events.md) are separate extension points. API lifecycle hooks
do not run in worker processes; declared `Plugin.tasks` are discovered separately.

## Public routes and Celery tasks

Declare all endpoints in `Plugin.router`. Access is selected per endpoint:

- Apply `@public_endpoint` (from `plugins.base`) immediately below the FastAPI
  route decorator to explicitly allow anonymous access.
- Add `Depends(require_permission("apps:read"))` to the route decorator's
  `dependencies` for a specific permission. Each endpoint can choose a different key.
- Add `Depends(get_current_user)` for authenticated access without an additional right.
- Endpoints without any of these declarations remain superuser-only.

Authentication dependencies in function parameters and nested dependencies are
also recognized. Public marking does not remove explicit authentication dependencies.
`manifest.permission` does not impose an additional endpoint permission.
Routes default to `/api/v1/plugin-api/<id>` and are blocked when the plugin
is not running. The same checks apply to dynamically discovered user plugins.

Apply `@route_prefix("/your-prefix")` from `plugins.base` below the FastAPI route
decorator to replace the default plugin prefix for that endpoint. The global
API prefix remains; an empty prefix mounts the endpoint directly below `/api/v1`.
Choose paths that do not overlap core or other plugin endpoints.

Activity Bridge demonstrates `GET /api/v1/integrations/activity/info` (public) and
`GET /api/v1/activity/events` (requires `apps:read`; superusers also have access).
Enable the plugin to use these routes.

Declare synchronous, module-level functions in `Plugin.tasks`. Celery registers
these as `plugin.<plugin_id>.<function_name>` from built-ins and packages in
`PLUGINS_DIR` at application startup. Activity Bridge provides
`plugin.activity_bridge.summarize_activity`, taking a list of event names and
returning counts. Publish with Celery's `send_task` using that name and JSON args.
The global result backend remains disabled; the example return value is not stored.

Registration does not instantiate the plugin or call its API lifecycle hooks.
Tasks own their resources and cannot use an API instance's context. API enable/disable
controls routes and event subscriptions, not worker task registration or queued tasks.
Deploy the same plugin files and `PLUGINS_DIR` to producer and worker processes;
restart them after changing task declarations. API package hot reload does not update
Celery workers. Invalid packages and duplicate task names fail worker startup.
General job handlers still require separate registration in both API and worker.

# Plugins

Open **Admin → Plugins** (`/plugins`) as a superuser to inspect installed plugins,
edit their JSON configuration, start or stop them, and retry lifecycle failures.
The registry initially contains no plugins. User plugins load dynamically without
restarting the backend. Built-in registry changes still require deployment.
Dependencies belong in the normal deployment/lockfile workflow.

## Installation

Three sources are supported: built-in registry entries, packages in the user
plugin folder, and ZIP upload through **Admin → Plugins** (`POST /plugins/install`).
Set `PLUGINS_DIR` in the backend settings/environment (default `./data/plugins`,
relative to the backend working directory). Use a persistent shared directory
for all API workers/replicas. The page displays its resolved path; paths cannot
be changed by API. `GET /plugins/settings` also reports import failures.

A user package contains `plugin.json` (the fields of `PluginManifest`) and
`__init__.py` exporting a `Plugin` subclass with an identical manifest. Relative
imports are supported. The folder name must equal the manifest ID. ZIPs contain
these files at the root or inside one directory. Uploads are limited to 20 MiB,
100 MiB extracted and 1,000 entries; traversal, symlinks and bytecode are rejected.
Duplicate IDs return 409, including built-ins. ZIPs do not overwrite installations.
Imports are trusted backend code; only superusers can upload. Python dependencies
must already be installed through the deployment workflow.

Each worker scans every five seconds, including when no plugins exist yet.
New packages are registered, changed packages are stopped and reloaded, and
removed packages are stopped and their routes removed. Publish folder changes
atomically; avoid editing a running package one file at a time. State/configuration
remain in the database. Plugin lifecycle runs in each worker, not once globally.
No Gunicorn reload is required. React source extensions still require a frontend
build; linked catalog apps use the existing application installation mechanism.

## Register a plugin

Create a Python package under `backend/app/plugins/` (or an installed package).
Subclass `Plugin` from `app.modules.plugins.base` and provide:

- `manifest`: `PluginManifest(id, name, version, description)` from `schemas`.
  Optional `author`, HTTP(S) `homepage`, and `license` stay in the installed manifest.
- `config_model`: a Pydantic model derived from `PluginConfig`; extra fields are
  rejected by default. Defaults appear in the schema; required fields must be
  configured before starting.
- `async start(context, config)`: acquire resources and start any local listeners.
- `async stop()`: release resources and cancel/await owned tasks. It must also work
  after a partially failed start and support retry after a failed stop.
- Optional `router`: a FastAPI `APIRouter`.

For built-ins, import the class in `app/modules/plugins/registry.py` and add it to
`INSTALLED_PLUGINS`. For dynamic plugins, export it as `Plugin` from the user package. IDs must be unique. All plugins start disabled unless their
saved desired state enables them. Hooks have a ten-second timeout.

The context exposes the shared async `session_factory`, `datastore`, and
`namespace` (`plugin.<id>`). The namespace is registered on start. Plugins can
store/share JSON without their own tables. Plugins needing relational models must
register those models through the normal module registry and Alembic workflow.

## API and access

Management endpoints are superuser-only:

| Endpoint | Operation |
| --- | --- |
| `GET /api/v1/plugins/` | List manifest, desired enabled state, local status, configuration and schema |
| `GET /api/v1/plugins/{id}` | Inspect one installed plugin |
| `PUT /api/v1/plugins/{id}/config` | Replace configuration using a `config` JSON object |
| `POST /api/v1/plugins/{id}/start` | Enable/start or retry a failed start |
| `PUT /api/v1/plugins/{id}/navigation` | Set `show_in_nav` without restarting |
| `POST /api/v1/plugins/{id}/stop` | Disable/stop without deleting data |

Unknown plugins return 404; invalid configurations return 422 without changing
saved settings or a running instance. Hook failures return a status record with
`status: error`; `enabled` expresses desired state, not proof that startup succeeded.
Details remain in backend logs. Changes to enabled configurations restart them.
Repeated successful start/stop calls are idempotent.

A plugin router is mounted at `/api/v1/plugin-api/<id>` at application construction.
Its routes reject requests while the local plugin is stopped or failed. They are
superuser-only by default. To allow other users, set `manifest.permission` to an
existing RBAC permission and grant it through normal role/user administration.
Individual routes must still enforce ownership and any finer-grained permissions.
Regenerate the OpenAPI client after changing registered routes.

## Frontend pages

The Plugins page supplies generic configuration/status controls. Set the optional
`manifest.app_id` to an existing browser application in the Apps catalog to expose
an **Open app** link when running. Enable **Show in navigation** to add it to
**Plugin apps** in the sidebar. The menu only lists running plugins and ready,
enabled apps for users with both plugin and app permissions. App installation, serving and launch permissions
remain managed by the existing Apps module. Native React extensions must be added
at build time; this manager does not dynamically load React bundles.

## Processes and persistence

Desired state is stored in the `plugin` database table with a unique plugin ID,
enabled flag, `show_in_nav` (default false), JSON configuration, and creation/update timestamps. The migration
creates this table; downgrade removes it. Plugin-owned data continues to use the datastore. Saved configuration is JSON and readable by superusers. Stopping or
removing a registration leaves plugin data and settings intact.

Each API process owns its own plugin instances and checks desired state every five
seconds. Management calls also reconcile locally. Configuration and activation updates are serialized per plugin in the database
so toggling activation does not overwrite a concurrent configuration update. The UI polls status every five seconds.
A healthy process can start even when another plugin's startup hook fails.

Hooks run once **per API process**, not once for the entire deployment. Use the
existing Celery job mechanisms for durable or singleton background work; plugin
hooks must not assume global exclusivity. On shutdown the manager stops instances
before the database resources are disposed. A failed stop retains the instance for
retry and prevents a replacement from starting until cleanup succeeds.

`GET /api/v1/plugin-menu/` is authenticated and returns only permitted menu entries,
without configuration or lifecycle diagnostics.

# Modules

## Startup contract

`APP_MODULES` is a JSON array of installed Python import paths. The default is
`["app.modules.tasks.module", "app.modules.webapps.module", "app.modules.notes.module"]`. Each path exports `create_module(role)` and returns a
`Module` descriptor with a unique name, optional API router, optional worker-registration
hook, optional Flask blueprint, required module names, a tuple of SQLAlchemy model classes, and an optional `static_dir`.

The four roles are `api`, `flask`, `worker` and `metadata`. A module may import its API adapter
only in the API role, and its Celery adapter only in the worker role. This avoids
constructing irrelevant adapters in a process. HTTP applications load modules at startup.
Optional Celery application contexts also construct an application per task. A restart applies configuration changes; hot reload is not implemented.

Duplicate paths/names, invalid import paths, missing factories and invalid descriptors
fail startup. Import/factory exceptions remain visible. Module paths are trusted operator
configuration and execute installed Python code. They are never accepted from HTTP clients.
External modules must be installed as Python packages or mounted into a Python search
directory. The loader does not download modules or install their dependencies.

## External modules in Docker and Kubernetes

External modules use the same `create_module(role)` contract as built-in modules.
Mounting files makes them available to the container; Python must also be able to import
their packages. Use distinct top-level package names rather than mounting over the
application's installed `app` package.

### Search paths and module paths

These settings have different purposes:

| Setting | Contains | Multiple values |
| --- | --- | --- |
| `PYTHONPATH` | Container directories containing Python packages | Colon-separated on Linux |
| `APP_MODULES` | Import paths exporting `create_module(role)` | JSON array |
| `SCHEMA_MODULES` | Import paths of all modules owning database models | JSON array |

For packages at `/extensions/company_reports/module.py` and
`/extensions/company_audit/module.py`, set `PYTHONPATH=/extensions`. Each package should
also contain an `__init__.py`. Their entry-point paths are `company_reports.module` and
`company_audit.module`. One search directory can contain any number of modules.

If packages are mounted in separate directories, use a value such as
`PYTHONPATH=/extensions:/vendor-modules`. Paths refer to directories **inside the container**,
not host directories. For a package using a `src` layout, add its `src` directory instead.
Installed packages already on Python's search path do not need `PYTHONPATH`.

Add external entry points to `APP_MODULES`, preserving the built-in modules you need.
For example, a value retaining tasks, webapps and notes is
`["app.modules.tasks.module","app.modules.webapps.module","app.modules.notes.module","company_reports.module","company_audit.module"]`.
Setting this variable replaces the configured list; it does not append to it.

### Docker / Compose

Bind-mount the host directory containing the module packages into `/extensions`, preferably
read-only. In a Compose service, this corresponds to a volume entry such as
`./external-modules:/extensions:ro`. Set `PYTHONPATH=/extensions` and the desired
`APP_MODULES` JSON string in that service's environment.

For this repository's `compose.app.yml`, add these settings through a Compose override
file or adapt the service definitions. Apply the mount and environment to `api`, `worker`,
and any enabled `worker-routing` or `flask` services that load the external modules.
Give the `migrate` service the same code when an external module is in `SCHEMA_MODULES`.
A module configured in a process must be importable there, even if its factory returns
an empty descriptor for that process's role.

The runtime user in the provided image has UID 10001. Mounted package directories and
files must be readable by that user. Keep writable application data in a separate volume.

### Kubernetes

Mount a volume containing the same package layout into `/extensions` using the container's
`volumeMounts`, with `readOnly: true`. Supply `PYTHONPATH`, `APP_MODULES`, and, where needed,
`SCHEMA_MODULES` as environment variables in the Pod template. Environment values are
strings; `APP_MODULES` and `SCHEMA_MODULES` must contain JSON arrays.

Declare the corresponding volume under the Pod's `volumes`. A PVC or an init container
populating an `emptyDir` can provide the module files. An `emptyDir` starts empty; mounting
it alone does not supply code. Ensure that every replica receives the same module version.

Repeat the configuration in separate API/worker Deployments and in the migration Job as
needed. Complete the migration Job before starting processes that use new tables.
After changing module code or configuration, roll out the affected workloads: this
application loads modules at process startup, not when mounted files change.

### Dependencies, data and frontend files

A mount does not install Python dependencies. Include required libraries in the images
used by the relevant services. Keep module and application versions compatible.

Modules using only the [DataStore](datastore.md) do not need their own tables or migrations.
For modules with models, add their paths to `SCHEMA_MODULES` and register the models in
their descriptors. External Alembic revision files are **not automatically discovered**:
include reviewed revisions in the application's migration directory or explicitly configure
Alembic revision locations. Merely mounting a module does not apply its schema changes.

Module-owned templates can live alongside the mounted code and be registered using
`FrontendPage`. Set `Module.static_dir` to the module's public asset directory to serve
its JavaScript, CSS and images automatically. See [module assets](#module-static-assets).
New Tailwind utility classes may still require rebuilding the shared stylesheet.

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

See [operations](../operations.md) for Flask/Jinja, queue routing and execution contexts.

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

## Module static assets

The shared frontend uses the same type-based layout under `src/app/frontend/static/`:
`css/`, `js/`, `images/`, `data/` and `licenses/`. Their public paths start with
`/static/` followed by the directory and filename. Template `assets` keys remain filenames
such as `app.js`; their values include the type directory and cache version.


Set `static_dir` on the module descriptor to a `Path` pointing to its public asset root.
Resolve it relative to the module file so it works both when installed and when mounted.
Keep files organized by type inside that directory:

| Directory | Contents | Public URL for a module named `reports` |
| --- | --- | --- |
| `static/css/` | Stylesheets | `/module-assets/reports/css/style.css` |
| `static/js/` | JavaScript | `/module-assets/reports/js/app.js` |
| `static/images/` | Images and icons | `/module-assets/reports/images/logo.svg` |
| `static/fonts/` | Web fonts | `/module-assets/reports/fonts/body.woff2` |

Only create the subdirectories you need. Additional directories and nested paths are
supported. `static_dir` points to `static/`, not to an individual type directory.

FastAPI mounts the directory automatically when the module is enabled and
`SERVE_FRONTEND=true`. Templates receive `module_assets`, a mapping from module name
to its asset base URL. Append `/css/style.css`, `/js/app.js`, or another relative file
path when defining stylesheet, script or image references. The base URL is generated
from the request and supports application root paths. File types determine response
content types; no manual routes are required. The shared `assets` mapping is unchanged.

Module names used for assets must start with a letter or digit and contain only letters,
digits, underscores, dots or hyphens. Each module gets its own URL prefix. Missing asset
directories and explicit route conflicts fail startup. `/module-assets/` is reserved
and cannot be used for frontend page routes. Disabling a module removes its asset mount.

All files under `static_dir` are public; keep templates, Python files and configuration
outside it. Directory listings are disabled and symlinks cannot escape the asset root.
Include assets in package data when distributing a wheel, or in the mounted module folder.

For Docker and Kubernetes, mount module code and assets into the API container together.
The supplied Nginx configuration already proxies `/module-assets/` to the API, so no
frontend-image rebuild or second mount is needed for these files. A custom ingress or
proxy must route this prefix to the API too. Additional Python dependencies still belong
in the image. The browser loads the files referenced by the template; they are not injected
automatically, and Tailwind does not compile external templates at runtime.

## Modular FastAPI frontend

With `SERVE_FRONTEND=true`, FastAPI renders Jinja templates. API-role module descriptors
can register `frontend_pages`, a tuple of `FrontendPage` values from `app.modules.registry`.
Each page declares a title, an absolute HTTP path, a template `Path`, an optional `group`,
and optional `sidebar` pairs of link title and section anchor. Pages sharing a group appear
under one expandable top-level navbar entry. Its dropdown contains the subpage links,
with the current page highlighted. Click or keyboard activation opens the dropdown;
Escape, moving focus outside, or clicking outside closes it. Ungrouped pages get their
own main-menu link;
sidebar links appear only on the owning page. Disabled modules contribute no pages or links.
Duplicate page paths and collisions with existing routes fail startup.

Templates receive `request`, `page`, `pages`, `menu_tree`, `assets`, `module_assets`, and `mount_flask`. Template lookup checks the
page's directory first, then the shared frontend directory. Extend `index.html` and override
`content`, `scripts`, and optionally `footer` to reuse navigation without loading the task
manager script. Jinja HTML autoescaping remains enabled. Templates and navigation metadata
are trusted module code, not client-provided input. Package module templates as package data.

The tasks module supplies the `Taskmanager` main menu with separate pages: `Example tasks`
at `/tasks/examples`, `Workers` at `/tasks/workers`, and `History` at `/tasks/history`. The shared
`frontend/index.html` is the shared base layout. Module templates live in
`frontend/modules/<module-name>/`; the tasks directory contains `examples.html`,
`workers.html`, `history.html`, and `websocket.html`, which extend the shared layout.
The navbar stays visible on every screen size, with links wrapping when space is limited.
There is no separate mobile menu button.
Top-level dropdowns float below their entry and are constrained to the viewport on desktop
and mobile. Nested groups expand inside their parent dropdown. Sidebars
stack above content on small screens; history tables scroll within their own container. Each page loads only its relevant data and controls. The separate WebSocket client
menu entry opens `/tools/websocket`. The WebSocket client connects to the
same host at `/websocket`, discovers installed module methods through `rpc.discover`, shows
method metadata, and submits JSON-object parameters to internal handlers. It displays
responses and notifications, retaining the latest 100 messages. Calls can change application
state. Connections are manual and close when leaving the page.

The standalone frontend container serves compiled static assets and proxies Jinja page
requests to FastAPI. Keep `SERVE_FRONTEND=true` on that API. Build the frontend image target
for updated Tailwind assets; rebuild the API image for updated templates and module code.
For local CSS generation, run `uv run --locked python scripts/frontend.py` from the repository root.
The Tailwind input scans shared HTML, module templates recursively, and task-manager
JavaScript, including module JavaScript. Templates in `frontend/modules/<module-name>/` are included in Python packages
and the Docker frontend build. Templates outside this directory need package-data entries,
Tailwind `@source` entries, and corresponding copies in the Docker frontend-build stage. See [containers](containers.md).

Use `uv run --locked python scripts/frontend.py --watch` during template development for automatic
CSS generation. Application-specific CSS lives separately in `frontend/static/css/custom.css`.

## Embedded pages and custom navigation

API documentation opens at `/tools/docs` inside the shared layout. When `MOUNT_FLASK=true`,
Flask opens at `/tools/flask`, embedding `/legacy/`. The raw application URLs remain
available. Embedded pages fill the area below the navbar. Its ↗ action opens the page
in a new tab when framing is blocked. Remote pages load directly in the browser; there is no server-side URL
proxy. HTTPS deployments cannot embed HTTP pages when the browser blocks mixed content.

The Menu editor at `/settings/menu` manages SQL-backed custom links independently of
the task-tracking backend. App-linked entries are hidden when the webapps module is disabled.
Apply all pending migrations with
`./scripts/migrate.sh upgrade head` before using it. This also applies earlier pending
migrations. The `menu_links` table is registered as core schema metadata. If the menu
storage is unavailable, built-in pages still render and the editor reports an error.

Each entry has a title, URL, optional group, numeric position, visibility and embedding
flag. Slash-separated groups such as `Apps / Utilities` create nested menus. Equal group names share a dropdown, including groups supplied by modules. Custom
entries are ordered by position then title, after built-in entries. Without a group they
appear directly in the navbar. Edits apply on the next page request without a restart;
saving or deleting reloads the editor and its menu. Disabled entries disappear and their
embedded route returns 404.

Built-in page and group names and icons are editable in the Menu editor. Defaults live
in the DataStore namespace `navigation.defaults`; changes are stored in
`navigation.overrides`. Resetting an override restores its default. These presentation
changes preserve module route paths and original group identities. The editor uses
GET/PUT/DELETE `/api/v1/menu/pages` for these entries. See [DataStore](datastore.md)
for storage details.

The editor uses GET/POST `/api/v1/menu` and PUT/DELETE `/api/v1/menu/{id}`. Only absolute
local paths and HTTP(S) URLs without credentials are accepted. New-tab links use
`noopener noreferrer`; embedded pages cannot navigate the top-level page through the
iframe sandbox. Store only trusted destinations, especially same-origin applications.
Browser cross-origin writes are rejected. Menu management inherits the application's
authentication configuration. With `AUTH_ENABLED=true`, menu APIs and the editor require
`navigation:manage`. See [users and roles](auth.md) for setup and shared permission checks.
Protect the application at the deployment boundary when exposing the editor to others.

Templates live in `frontend/modules/menu/`. Custom CSS stays in `static/css/custom.css` and
is not overwritten by Tailwind builds. Rebuild/restart the API image to include the new
routes and templates; rebuild the frontend image to ship updated static assets.


Menu entries support an optional Unicode/emoji `icon` and an `icon_only` flag. Icon-only
entries retain their title as an accessible label and tooltip. A symbol is required when
hiding text; HTML and SVG are never interpreted from stored icon values. Apply migration
`0007_menu_icons` before using these fields. Module `FrontendPage` descriptors support the
same fields. For grouped entries, the first entry supplies the group's symbol.

The optional `app.modules.webapps.module` adds the Apps workspace, release installation,
ZIP imports and SQL-backed catalog management. Menu entries may reference an
`application_id` instead of copying a URL; the shared application form configures install
methods directly from the menu editor. Apply migration `0008_application_catalog`. See [Web apps](webapps.md) for storage, migration and
operation. Removing the runtime module hides its routes; it does not delete installed apps.

## Start dashboard

The core frontend serves `/` as a dashboard with API status, active workers, the five
latest tasks and application shortcuts. Example task forms are at `/tasks/examples`.
Task and app panels appear only when their modules are enabled. Each panel reports its
own unavailable or empty state. Data refreshes every 30 seconds while the page is visible
and on Refresh; the dashboard does not start tasks or install applications.

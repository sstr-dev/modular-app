# Static web apps

## Enable and open

Include `app.modules.webapps.module` in `APP_MODULES`; it is enabled by default. Restart the
API after changing module configuration. Open `/webapps` or the Apps navbar entry. The
module adds no Celery tasks. Apply migrations through `0009_application_menu` with
`./scripts/migrate.sh upgrade head` before starting the API. Catalog configuration, install
methods and release state use the application database, independently of task tracking.

The dashboard provides category filters, update checks and persistent workspace sessions.
Use Configure app to open the menu editor for installation/update, ZIP upload, service
configuration and rollback. Application settings and menu placement are managed there.
The catalog contains static apps and configurable service links. A link does not install
its server backend. No executable installer or downloaded Python/shell code is run.

## Installation and updates

Choose Configure app, then Install in the menu editor. The manager resolves the latest published non-prerelease
GitHub release and one matching ZIP asset. Update uses the same operation; an already
installed version is left unchanged. Checks are cached for the entry's `update.interval`
(default 24 hours). Opening the dashboard checks installed release apps when due; Check
updates forces a fresh check. Checks do not run while the dashboard is closed and never
install updates automatically. GitHub rate limits or missing/ambiguous assets produce an
error without replacing the current installation.

Downloads use HTTPS, bounded GitHub-host redirects and a 100 MiB limit. A published SHA-256
digest is verified when available. An app without a published digest relies on HTTPS and
the configured source. Extraction rejects path traversal, symlinks, special files,
duplicate paths and encrypted archives. Limits are 10,000 entries and 512 MiB extracted.
Only install trusted static applications: they run in the application's browser origin.

ZIP apps need `index.html` in the root or one unambiguous nested entry. Create an application in the menu editor with installation method ZIP, save it,
then upload the archive in its application form. Reusing a ZIP app's ID updates it; release and service IDs
cannot be overwritten by ZIP uploads. The API streams raw `application/zip` uploads and
needs no multipart dependency. Apps must support relative assets or `/apps/<id>/`; absolute
root assets and arbitrary server-side routes are not rewritten.

Installations are staged as immutable generation directories. A SQL transaction
activates the new version together with its metadata. Revision checks reject concurrent
catalog changes; a failed transaction removes the staged generation and preserves the
active version. Failed preparation leaves the active version intact.
The previous active version is retained; Previous version swaps both pointers and their
version labels. Older rollback files are removed after a successful new activation.
Process file locks serialize mutations across API workers sharing the storage directory.
Use a local filesystem with working POSIX locks, not separate ephemeral API disks.
In-flight old asset requests may finish while an update activates; reopen the app afterward.

## GitHub repository files

Choose **GitHub repository files** for static apps distributed directly in a public
repository, without a release ZIP. Enter `owner/repository`, click **Load repository
files**, and select the HTML entry plus all assets it needs. Save, then choose
**Install / update**.

This method follows the repository's default branch. Each installation resolves a
commit and downloads all selected files at that exact commit, preserving their paths.
No build tools or backend programs run. Update checks compare commits and the selected
file configuration; installation remains manual. Rollback uses the previous generation.
A failed download or missing selected file leaves the active installation untouched.

The selection is stored in `install.asset` as exact paths, one per line, limited to
200 characters in total. The picker excludes symlinks and submodules. Selected downloads
are limited to 100 MiB in total; incomplete or oversized repository trees are rejected.
Use the optional application subdirectory and HTML entry fields for nested applications.
An existing application's installation method cannot change; create a new ID if needed.

## Workspace and navigation

With Open in workspace enabled, opening an app creates a frame. The Workspace selector
switches between the dashboard and apps without destroying existing frames or their form
state. Close session destroys only the selected frame. Page reload or leaving the Apps
page ends the workspace; it does not delete installed files. Configuration and installation
controls open the menu editor, leaving the workspace. After updates or rollback from another
tab, reload affected app frames to use the new files. USB, serial and fullscreen permissions are delegated to frames;
browser support, secure-context requirements and user permission still apply.

Entries with `iframe=false` always open externally. Every configured or installed app also has a ↗ new-tab action.
Remote sites can block framing, and HTTPS pages cannot freely embed HTTP services; the
manager does not bypass those browser restrictions or proxy service credentials.

The menu editor saves an `application_id` reference. Destinations resolve from the current
application record, so service URL changes also update linked menu destinations. Select an
application or custom URL and set group, position, visibility and symbols. Configure app
on a menu entry opens its application settings directly. Uninstalled applications lead to
this configuration form; disabling the webapps module hides its linked menu entries.

## Catalog editing

Configure app on a workspace card opens the application form in the menu editor.
Choose an installation method, fill its fields and save. Release installation, checking,
rollback and ZIP upload are available directly in this form. Use New application to
create an entry. No JSON editing is required. IDs use 1–64 lowercase letters, digits and hyphens. Fields are `name`,
`description`, `category`, `url`, `homepage`, `iframe`, `install`, `source` and `update`.
`install.type` is `github-release-zip`, `github-repo-files`, `zip` or `link`. Release entries require
`source.repo` (`owner/repository`) and `install.asset` (an unambiguous filename/glob).
Optional `install.strip_dir` and `install.entry` select the archive root or HTML entry.
Links use `url`; an empty URL represents a service that still needs configuration.
An existing ID cannot change installation type.

The `applications` SQL table stores normalized configuration, the install method, update
interval, current/previous generation references and release metadata. Migration `0008`
seeds nine initial catalog entries; runtime code does not read a bundled catalog or JSON
state. `menu_links.application_id` is a foreign key to this table. Both models belong to
core navigation metadata, so they remain registered when the optional module is disabled.
The service composes the shared Database, a SQL repository and a file-only storage adapter.
HTTP endpoints call these use cases; templates share one application editor.

Installation files live below `WEBAPPS_ROOT/releases/`. Back up the SQL database and this
directory together while writes are stopped. Never commit runtime contents. Container images
contain migrations, templates and JavaScript, but no installed app files or private URLs.

## Migrate the previous JSON catalog

Stop API writes and installations, back up the database and `WEBAPPS_ROOT`, then run from
the repository root:

```bash
./scripts/migrate.sh upgrade head
uv run --locked python -m app.modules.webapps.migrate_catalog
```

The importer uses `DATABASE_URL` and `WEBAPPS_ROOT` from the application settings.
`--source /path/to/state.json` selects another previous state file. It imports catalog
overrides and installation metadata, validates generation files, and connects existing
menu URLs when exactly one application matches. All SQL changes commit together. Repeating
the command preserves already imported or edited records. The old JSON remains a backup
and is no longer read during operation. Restart the API after migration.
Migration `0009` creates menu entries for apps present when it runs. Apps imported afterward
can be linked through the menu editor; the importer connects existing matching URLs but
does not create additional menu entries.

## Import an existing installation

Stop writes/installations in the previous manager while copying its files. The importer
reads its project catalog, user catalog overrides, installation metadata, installed apps
and one backup version per app. It never modifies or deletes the source. Run from the
repository root:

```bash
uv run --locked python -m app.modules.webapps.migrate_legacy \
  --catalog /path/to/previous/project/catalog.json \
  --source-root "$HOME/.local/share/webapps"
```

The destination defaults to `WEBAPPS_ROOT`; `--destination /path/to/new/storage` overrides
it. Existing destination IDs are skipped, so retries do not overwrite apps configured in
the new manager. The import stages all files before committing SQL records. Symlinks, special
files and oversized trees are rejected. This is an operator CLI, not an HTTP endpoint
accepting arbitrary server filesystem paths.

After importing, restart the API, open the Apps workspace and review app/service behavior.
Keep the old directory as a rollback copy until you have confirmed the replacement. Old
PID files, logs and desktop launchers are not copied. Use this project's start/stop scripts
for the new service; the importer does not kill listeners, modify desktop entries or
remove the previous project. Browser local storage and device permissions belong to their
original origin and are not transferred by copying application files; a changed host/port
can require configuration and permission again.

## API and deployment

- GET `/api/v1/webapps`: catalog, installation state and available actions.
- GET `/api/v1/webapps/repository-files?repo=owner/name`: list selectable default-branch files.
- PUT `/api/v1/webapps/{id}`: save a validated catalog entry.
- POST `/api/v1/webapps/{id}/actions/install`: install/update a release app.
- POST `/api/v1/webapps/{id}/actions/check?force=true`: force an update check.
- POST `/api/v1/webapps/{id}/actions/rollback`: activate the retained previous version.
- POST `/api/v1/webapps/{id}/zip?name=...`: raw ZIP import.
- GET `/apps/{id}/...`: serve files from the currently active generation.

Mutations reject cross-origin browser requests and inherit deployment access controls.
There is no new login or administrator role; do not expose installation endpoints to
untrusted users. Downloads and archive extraction run in threads; database operations use async sessions.
Operations are synchronous HTTP requests, not Celery jobs; keep the page open while they
finish. Cancellation does not interrupt file activation halfway through.

Compose stores installations in `/app/data/webapps` on the existing data volume. The
frontend proxy permits 100 MiB only for ZIP upload routes and uses a longer timeout for
installer operations. Rebuild API and frontend targets after deploying this feature;
workers need no app files. Module removal leaves stored files intact for later reuse.

## Application navigation

Apply `./scripts/migrate.sh upgrade head` to import existing applications into the menu
editor (migration `0009_application_menu`). Already linked applications are preserved.
The navbar contains **Apps → Manager** and **Apps → Category → Entry**.
In the menu editor, a group such as `Apps / Utilities` defines this hierarchy.
Entries reference their application and can be renamed, reordered, hidden or removed
without deleting the application. New menu links use the app category as their default
group; subsequent category changes do not overwrite manually edited menu groups.

## Appearance

The navbar theme selector offers Auto (system preference), Dark and White. The selection
is saved in browser local storage and applies across pages. Embedded third-party apps
keep their own theme controls. The ↗ action on workspace cards opens an app in a new tab.
The workspace is optional: it retains open frame sessions while switching apps; direct
menu navigation remains available without using it.

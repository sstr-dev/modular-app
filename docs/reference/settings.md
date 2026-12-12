# Settings reference

[Documentation](../README.md) · [Installation and operations](../operations/operations.md)

## Where settings are stored

| Location | Contents | When changes take effect |
| --- | --- | --- |
| Root `.env` / process environment | Backend, database, storage, workers, integrations | Getters cache per process; restart affected API/worker/Beat/monitor processes |
| `frontend/.env` | `VITE_*` | Rebuild the frontend; restart the development server |
| **App settings** page (superusers) | General (name, public URL, login options), [Notifications](../guide/notifications.md), [Spool inventory](../guide/filaments.md#spool-inventory-spoolman-or-filaman), [Home Assistant](../guide/costs-energy.md#smart-plugs-home-assistant), [Paperless-ngx](integrations/paperless.md#paperless-ngx), [NetBox](integrations/netbox.md#netbox), [Wazuh](integrations/wazuh.md#wazuh), [Forgejo packages](../guide/devices.md#firmware-from-the-package-registry), [Costs](../guide/costs-energy.md#print-costs), Storage (read-only) | Immediately in the saving process, within about 10 seconds in other processes |
| Database / administration UI | OIDC provider, plugin configuration, event rules, schedules, app catalog, printers, cameras, plugs | Without a restart; configuration changes restart active plugins |

On the App settings page, a field whose environment variable is set to a
non-default value is shown **locked**: the environment wins over the stored
value. Secret fields (SMTP password, FilaMan API key, Home Assistant, Paperless and
NetBox tokens, Wazuh passwords, Pushover keys) are write-only and stored encrypted with `DB_ENC_KEY`; without
the key they can only be set in the environment. Connection sections have a
**Test** button.

Process variables take precedence over `.env`. Empty environment values are ignored;
unknown settings are ignored, not automatically implemented. Relative file paths
refer to the working directory. Start backend processes from `backend/`. Do not
commit secrets or embed them in client builds. `.env.example` documents every
variable with examples.

## API, database, and logs

Source: [core/config.py](../../backend/app/core/config.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `PROJECT_NAME` | Required | API title, default sender name, and email text |
| `APP_VERSION` | `dev` | Version shown in the footer and returned by `/utils/version`; set by the container build |
| `APP_REVISION` | Unset | Source revision (commit) of the build; set by the container build |
| `DATABASE_URL` | Required | SQLite or PostgreSQL; supported URLs are normalized to async drivers |
| `SQLALCHEMY_ECHO` | `false` | SQL debug output; may expose SQL parameters |
| `FASTAPI_ENV` | Unset | `development`/`test` enable API documentation; `development` also enables the private development route; other values: `staging`, `production` |
| `DEBUG` | `false` | Boolean configuration value, currently without its own runtime use; does not replace `FASTAPI_ENV` or CLI reload |
| `API_V1_STR` | `/api/v1` | API prefix; changes require a matching regenerated frontend client |
| `CORS_ORIGINS` | Empty | Comma-separated allowed frontend origins |
| `SERVE_FRONTEND` | `false` | FastAPI serves built frontend files |
| `SERVE_FRONTEND_PATH` | Unset | Alternative build path; otherwise `backend/app/frontend` |
| `SENTRY_DSN` | Unset | Enables Sentry, except in `development` |
| `LOG_LEVEL` | `INFO` | General logging level |
| `UVICORN_ACCESS_LOG_LEVEL` | `WARNING` | Uvicorn access logs |
| `SQLALCHEMY_LOG_LEVEL` | `WARNING` | SQLAlchemy logs |
| `ALEMBIC_LOG_LEVEL` | `WARNING` | Migration logs |
| `LOG_FORMAT` | `json` | `json` includes structured extra fields; `text` is more compact |
| `TIMEZONE` | `UTC` | Time zone for serialized audit timestamps; does not change the scheduler's time zone |

## Encryption keys

Source: [core/config.py](../../backend/app/core/config.py). Both accept 64 hex
characters (`openssl rand -hex 32`) or URL-safe Base64 of 32 bytes. Changing a
key makes existing encrypted values unreadable.

| Setting | Default | Effect |
| --- | --- | --- |
| `DB_ENC_KEY` | Unset | Encrypts secrets stored in the database: App settings secrets, camera passwords, device command keys |
| `OIDC_ENC_KEY` | Unset | Encrypts the OIDC client secret |

## Authentication, users, and bootstrap

Sources: [Auth](../../backend/app/modules/auth/config.py), [Users](../../backend/app/modules/users/config.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `SECRET_KEY` | Required | Signs authentication tokens; changing it invalidates existing signatures |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `11520` (8 days) | Lifetime of newly issued access tokens |
| `EMAIL_RESET_TOKEN_EXPIRE_HOURS` | `48` | Password reset token lifetime |
| `SERVICE_ACCOUNT_DOMAIN` | `service-account.internal` | Domain for new service-account addresses; existing addresses remain unchanged |
| `FIRST_SUPERUSER` | Required for bootstrap | Initial administrator's email |
| `FIRST_SUPERUSER_PASSWORD` | Unset | Password for a new account; 8–128 characters, not a default password |
| `FIRST_SUPERUSER_PASSWORD_FILE` | Unset | Password file; takes precedence over the password value |
| `FIRST_SUPERUSER_DISPLAY_NAME` | `Administrator` | Display name for a new account |

Bootstrap settings are used only by `app.initial_data`; they neither modify an
existing user nor force a password change at API startup. The `OIDC_*`
variables seed the SSO provider once; see
[Authentication and SSO](../guide/authentication.md#seeding-the-provider-from-the-environment).

## Plugins and installed apps

Sources: [Plugins](../../backend/app/modules/plugins/config.py),
[Apps](../../backend/app/modules/apps/config.py), [GitHub resilience](../../backend/app/modules/apps/resilience.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `PLUGINS_DIR` | `./data/plugins` | User plugin packages; resolved relative to the backend working directory |
| `PLUGINS_DEV_DIR` | unset | Development only (`FASTAPI_ENV=development`): read-only folder whose plugins are loaded from their source files and win over installed ones; see [developing and debugging plugins](../development/plugins.md#developing-and-debugging-plugins) |
| `WEBAPPS_ROOT` | `./data/webapps` | App files, incoming archives, and rollback versions; share between API and worker |
| `APP_LAUNCH_TTL_SECONDS` | `900` | Protected app launch session lifetime; 60–3600 seconds |
| `MAX_ARCHIVE_BYTES` | `104857600` (100 MiB) | Maximum app archive size |
| `MAX_EXTRACTED_BYTES` | `524288000` (500 MiB) | Maximum extracted app data |
| `MAX_ARCHIVE_FILES` | `10000` | File count per app archive |
| `GITHUB_REQUESTS_PER_MINUTE` | `30` | GitHub request budget |
| `GITHUB_FAILURE_THRESHOLD` | `5` | Failure threshold for GitHub cooldown |
| `GITHUB_COOLDOWN_SECONDS` | `60` | Cooldown duration; at most 3600 seconds |
| `APP_CHECK_MAX_RETRIES` | `3` | Retries for transient app-check failures; 0–10 |

Archive settings apply to apps. Plugin uploads have separate fixed limits:
20 MiB ZIP, 100 MiB extracted, and 1000 entries. The five-second plugin scan and
ten-second hook timeout are not currently environment settings.

## Printers

Sources: [Printer settings](../../backend/app/modules/printers/config.py),
[Production settings](../../backend/app/modules/production/config.py). Spool
inventory and Home Assistant can also be set under **App settings**.

| Setting | Default | Effect |
| --- | --- | --- |
| `PRINT_FILE_MAX_BYTES` | `536870912` (512 MiB) | Maximum print file size |
| `PRINT_FILES_PUBLIC_URL` | unset | Base URL agents use to download print files; defaults to the URL of the sending request |
| `PRINT_SEND_TIMEOUT_SECONDS` | `300` | How long sending a file waits for the agent; 10–3600 seconds |
| `PRINT_FILES_DIR` | `../data/print-files` | Legacy: files found here are moved into the [file storage](#file-storage) at API startup |
| `TIMELAPSE_DIR` | `../data/timelapse` | Frames of running [timelapses](../guide/cameras.md#snapshots-and-timelapses) until the print ends |
| `SPOOLMAN_URL` | unset | [Spoolman](../guide/filaments.md#spool-inventory-spoolman-or-filaman) base URL; unset disables the integration |
| `SPOOLMAN_TIMEOUT_SECONDS` | `10` | Timeout for Spoolman requests |
| `FILAMAN_URL` | unset | [FilaMan](../guide/filaments.md#spool-inventory-spoolman-or-filaman) base URL; requires `FILAMAN_API_KEY` |
| `FILAMAN_API_KEY` | unset | FilaMan user API key (spool read and consumption permissions) |
| `FILAMAN_TIMEOUT_SECONDS` | `10` | Timeout for FilaMan requests |
| `SPOOL_INVENTORY` | unset | `spoolman` or `filaman`; required when both URLs are set, otherwise the configured one is used |
| `HOMEASSISTANT_URL` | unset | [Home Assistant](../guide/costs-energy.md#smart-plugs-home-assistant) for smart plugs and notifications; requires `HOMEASSISTANT_TOKEN` |
| `HOMEASSISTANT_TOKEN` | unset | Long-lived access token |
| `HOMEASSISTANT_TIMEOUT_SECONDS` | `10` | Timeout for Home Assistant requests |
| `PAPERLESS_URL` | unset | [Paperless-ngx](integrations/paperless.md#paperless-ngx) for documents by reference; requires `PAPERLESS_TOKEN` |
| `PAPERLESS_PUBLIC_URL` | unset | Paperless address for links in the browser, if it differs from `PAPERLESS_URL` |
| `PAPERLESS_TOKEN` | unset | Paperless API auth token |
| `PAPERLESS_TIMEOUT_SECONDS` | `10` | Timeout for Paperless requests |
| `NETBOX_URL` | unset | [NetBox](integrations/netbox.md#netbox) devices and VMs linked to assets; requires `NETBOX_TOKEN` |
| `NETBOX_PUBLIC_URL` | unset | NetBox address for links in the browser, if it differs from `NETBOX_URL` |
| `NETBOX_TOKEN` | unset | NetBox API token (read access to DCIM and virtualization) |
| `NETBOX_TIMEOUT_SECONDS` | `10` | Timeout for NetBox requests |
| `WAZUH_URL` | unset | [Wazuh](integrations/wazuh.md#wazuh) server API, e.g. `https://wazuh:55000`; requires `WAZUH_USER` and `WAZUH_PASSWORD` |
| `WAZUH_USER`, `WAZUH_PASSWORD` | unset | Read-only API user (`agent:read`, `group:read`, `manager:read`) |
| `WAZUH_INDEXER_URL` | unset | Wazuh indexer, e.g. `https://wazuh-indexer:9200`, for inventory and vulnerabilities |
| `WAZUH_INDEXER_USER`, `WAZUH_INDEXER_PASSWORD` | unset | Indexer user that may read `wazuh-states-inventory-*` and `wazuh-states-vulnerabilities-*` |
| `WAZUH_DASHBOARD_URL` | unset | Dashboard address for links |
| `WAZUH_VERIFY_TLS` | `true` | Check certificates; turn off only for a self-signed certificate without CA file |
| `WAZUH_CA_FILE` | unset | CA certificate (PEM) inside the backend container for a self-signed certificate |
| `WAZUH_TIMEOUT_SECONDS` | `10` | Timeout for Wazuh requests |
| `FORGEJO_URL` | unset | Forgejo instance whose package registry holds the [station firmware](../guide/devices.md#firmware-from-the-package-registry), e.g. `https://git.example.com`; requires `FORGEJO_OWNER` |
| `FORGEJO_OWNER` | unset | User or organization the firmware package, the plugin repository and its packages belong to |
| `FORGEJO_FIRMWARE_PACKAGE` | `station-firmware` | Generic package CI uploads the images to |
| `FORGEJO_PLUGIN_CATALOG` | `true` | List the default [plugin catalog](../development/plugins.md#plugin-catalog) on the Plugins page |
| `FORGEJO_PLUGIN_REPOSITORY_URL` | unset | Repository with the default catalog index (`index-v1.json`), e.g. `https://git.example.com/owner/modular-app-plugins`; unset means `modular-app-plugins` of `FORGEJO_OWNER` on `FORGEJO_URL`. `FORGEJO_TOKEN` is sent only if it is on the same host |
| `FORGEJO_PLUGIN_REF` | `main` | Branch or tag the catalog index is read from |
| `FORGEJO_TOKEN` | unset | Access token, only for private packages (`read:package`) or a private plugin repository (`read:repository`) |
| `FORGEJO_TIMEOUT_SECONDS` | `30` | Timeout for registry requests and image downloads |
| `GITHUB_ACCESS_TOKEN` | unset | Optional token for [GitHub plugin catalogs](../development/plugins.md#plugin-catalog) without their own token: read access (Contents) to private repositories, API limit 5000 instead of 60 requests per hour |
| `GITHUB_TIMEOUT_SECONDS` | `30` | Timeout for GitHub requests and downloads |
| `PRODUCTION_CHANGEOVER_MINUTES` | `15` | Operator time between plates in the [schedule](../guide/production.md#schedule) |
| `PRODUCTION_STAFFED_HOURS` | `06:00-22:00` | Server-local hours when plates are confirmed; empty means always |
| `PRODUCTION_DEFAULT_PRINT_MINUTES` | `60` | Assumed duration for files without a slicer estimate |

Agent settings (`AGENT_*`) are listed in [Agents](../guide/agents.md#backend-environment).

## File storage

Source: [core/storage](../../backend/app/core/storage/base.py). See
[print files](../guide/print-files.md#file-storage) for moving to S3.

| Setting | Default | Effect |
| --- | --- | --- |
| `STORAGE_BACKEND` | `local` | `local` or `s3` |
| `STORAGE_DIR` | `../data/storage` | Directory of the `local` backend (can be a NAS mount) |
| `STORAGE_STAGING_DIR` | `STORAGE_DIR/.staging` | Local directory for uploads while their hash is computed; keep it on the same filesystem as `STORAGE_DIR` |
| `STORAGE_MAX_STAGED_BYTES` | `17179869184` (16 GiB) | Largest single upload that is staged, e.g. backup archives |
| `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET`, `S3_PREFIX` | Unset / empty prefix | S3-compatible target (AWS, MinIO, Garage, Hetzner, …); without keys the default AWS credential chain applies |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Unset | S3 credentials |
| `S3_ADDRESSING_STYLE` | `auto` | `auto`, `path` or `virtual` |
| `S3_TIMEOUT_SECONDS` | `30` | Timeout for S3 requests |

## Assets

Source: [assets/config.py](../../backend/app/modules/assets/config.py). Files are
kept in the [file storage](#file-storage) (namespaces `asset-images` and
`asset-documents`); see [Assets](../guide/assets.md#images-and-documents).

| Setting | Default | Effect |
| --- | --- | --- |
| `ASSET_IMAGE_MAX_BYTES` | `10485760` (10 MiB) | Largest image upload; the browser downsizes photos before upload |
| `ASSET_IMAGE_FETCH_MAX_BYTES` | `26214400` (25 MiB) | Largest image loaded from a web address (*From address*), before the browser downsizes it |
| `ASSET_DOCUMENT_MAX_BYTES` | `52428800` (50 MiB) | Largest document upload |
| `ASSET_REMINDER_DAYS` | `30` | Lead time of reminders for license expiry, contract notice/end and warranty end (1–365 days) |

## Graphs

Settings page tab **Graphs** (or the environment variable, which wins):

| Variable | Default | Purpose |
| --- | --- | --- |
| `GRAPH_SERVER_LAYOUTS` | `false` | Store positions dragged in graph views (locations, services, dependencies, agent topology) on the server, shared by all devices and by everyone who may edit that graph. Off: each browser keeps its own layout. Layouts are kept in the datastore (namespace `graph-layouts`); switching it off keeps them but stops saving |

## Devices

Source: [Device settings](../../backend/app/modules/devices/config.py). See [Devices](../guide/devices.md).

| Setting | Default | Effect |
| --- | --- | --- |
| `DEVICE_HEARTBEAT_SECONDS` | `60` | Heartbeat interval sent to devices; 10–3600 seconds |
| `DEVICE_OFFLINE_AFTER_HEARTBEATS` | `3` | Missed heartbeats until a device shows as offline; 1–20 |
| `DEVICE_PAIRING_MINUTES` | `10` | Lifetime of a pairing code; 1–60 minutes |
| `DEVICE_PAIRING_POLL_SECONDS` | `3` | How often a device asks for its token while pairing |
| `DEVICE_MAX_PENDING_PAIRINGS` | `20` | Open pairing requests at once; further requests get `429` |
| `DEVICE_FIRMWARE_MAX_BYTES` | `8388608` (8 MiB) | Maximum uploaded [firmware image](../guide/devices.md#firmware-updates) |
| `DEVICE_UPDATE_TIMEOUT_MINUTES` | `10` | A firmware update without result counts as failed after this time |

## Celery and monitoring

Source: [workers/config.py](../../backend/app/workers/config.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Shared queue broker for API, worker, and Beat |
| `WORKER_NAME` | `modular@%h` | Worker hostname; use unique names for concurrent workers |
| `WORKER_CONCURRENCY` | `1` | Number of parallel worker processes; increases resource usage |
| `WORKER_CONTEXT` | `worker` | Log label, not queue/task selection |
| `WORKER_TRACKING_URL` | Broker URL | Redis/Valkey for monitoring and protected app sessions |
| `WORKER_TRACKING_PREFIX` | `modular-app:workers` | Namespace; separate environments |
| `WORKER_HEARTBEAT_SECONDS` | `5` | Worker presence reporting interval |
| `WORKER_LEASE_SECONDS` | `20` | Worker becomes offline without renewal; at least three heartbeat intervals |
| `WORKER_RETENTION_SECONDS` | `86400` | Worker metadata retention; longer than the lease |
| `WORKER_TASK_RETENTION_SECONDS` | `86400` | Technical task metadata retention |
| `WORKER_TRACKING_LIMIT` | `2000` | Limit on indexed monitoring entries; 100–10000 |

These retention settings do not delete SQL jobs. Use `maintenance.cleanup` with
`config.succeeded_days=30`, `config.failed_days=90`, and `config.batch_size=1000`.
These are **job configuration fields**, not `.env` variables. Schedules store their
interval and next run in SQL. Beat ticks every 30 seconds; database times are UTC
epoch values and the frontend displays local time. No Celery result backend is configured.

## Email

Source: [notifications/config.py](../../backend/app/modules/notifications/config.py).
The SMTP values can also be set under **App settings → Notifications**, together
with Pushover and Home Assistant ([Notifications](../guide/notifications.md)).

| Setting | Default | Effect |
| --- | --- | --- |
| `FRONTEND_HOST` | `http://localhost:5173` | Base address for email links; adjust for same-origin hosting |
| `SMTP_HOST` | Unset | SMTP server; required with a sender address to enable email |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_TLS` | `true` | Use STARTTLS |
| `SMTP_SSL` | `false` | Direct SSL connection; TLS takes precedence in the sending code |
| `SMTP_USER`, `SMTP_PASSWORD` | Unset | Optional SMTP credentials |
| `EMAILS_FROM_EMAIL` | Unset | Sender address |
| `EMAILS_FROM_NAME` | `PROJECT_NAME` | Sender name |

## Frontend and container helpers

`VITE_API_URL` (in `frontend/.env`, embedded at build time) is the API origin
without `/api/v1`; empty means the page's own origin, and the Vite dev server
then proxies `/api` to `http://127.0.0.1:8000`. The app name shown in titles and
the footer comes from **App settings → General** at runtime; there is no build
variable for it.

`CONTAINER_COMMAND`, `COMPOSE_COMMAND`, and `CONTAINER_SERVICES` are JSON arrays for
container helper scripts; `COMPOSE_PROFILES` is a comma-separated profile list.
They do not start API or worker processes automatically. Actual script defaults and
examples are in the [container helper reference](../../backend/README.md#configurable-container-commands).


## Storage status and integrity

**App settings → Storage** shows backend, location, files and size per
namespace and free disk space; storage settings are environment-only.

Superusers can run **Integrity → Check** there to count
missing contents, orphaned blobs and orphaned bytes per registered namespace.
Printer files and camera media register their references with the storage core.
Unknown namespaces are reported as skipped and are never cleaned up.

**Verify content hashes** additionally reads contents and compares SHA-256.
Checks stop after 200,000 reference/blob checks; hashing reads at most 256 MiB.
Partial results are marked explicitly and do not establish that storage is healthy.
Files that disappear during hashing are skipped without stopping other checks.
Checks do not repair missing or corrupt files; restore them from a valid archive.

**Remove orphaned files** requires explicit confirmation. It re-reads committed
references under the maintenance lock in batches of up to 500 candidates and
preserves blobs modified within the last hour. Local storage uses file
modification time; S3 uses `LastModified`.
Unknown modification times protect a blob. Reused old blobs renew their grace
period, and uploads and cleanup are serialized within the supported single API
process. Do not run cleanup alongside other processes writing to the same store;
cross-process coordination remains part of the existing multi-process backlog.
No background deletion is scheduled. Audit entries contain deleted counts and
bytes, without file names. Backend failures show a partial report and still audit
completed deletions. The completion message includes removed bytes and protected
files; the table retains the last cleanup counts alongside a fresh check.

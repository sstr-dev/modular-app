# Settings reference

[Documentation](README.md) · [Installation and operations](operations.md)

## Where settings are stored

| Location | Contents | When changes take effect |
| --- | --- | --- |
| Root `.env` / process environment | Backend, database, plugins, mail, workers | Getters cache per process; restart affected API/worker/Beat/monitor processes |
| `frontend/.env` | `VITE_*` | Rebuild the frontend; restart the development server |
| Database / administration UI | Plugin configuration, event rules, schedules, app catalog | Without a global restart; configuration changes restart active plugins |

Process variables take precedence over `.env`. Empty environment values are ignored;
unknown settings are ignored, not automatically implemented. Relative file paths
refer to the working directory. Start backend processes from `backend/`. Do not
commit secrets or embed them in client builds.

## API, database, and logs

Source: [core/config.py](../backend/app/core/config.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `PROJECT_NAME` | Required | API title, default sender name, and email text |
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

## Authentication, users, and bootstrap

Sources: [Auth](../backend/app/modules/auth/config.py), [Users](../backend/app/modules/users/config.py).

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
existing user nor force a password change at API startup.

## Plugins and installed apps

Sources: [Plugins](../backend/app/modules/plugins/config.py),
[Apps](../backend/app/modules/apps/config.py), [GitHub resilience](../backend/app/modules/apps/resilience.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `PLUGINS_DIR` | `./data/plugins` | User plugin packages; resolved relative to the backend working directory |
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

Sources: [Printer settings](../backend/app/modules/printers/config.py),
[Production settings](../backend/app/modules/production/config.py).

| Setting | Default | Effect |
| --- | --- | --- |
| `PRINT_FILES_DIR` | `../data/print-files` | Uploaded G-code files; resolved relative to the backend working directory |
| `PRINT_FILE_MAX_BYTES` | `536870912` (512 MiB) | Maximum print file size |
| `PRINT_FILES_PUBLIC_URL` | unset | Base URL agents use to download print files; defaults to the URL of the sending request |
| `PRINT_SEND_TIMEOUT_SECONDS` | `300` | How long sending a file waits for the agent; 10–3600 seconds |
| `SPOOLMAN_URL` | unset | [Spoolman](filaments.md#spool-inventory-spoolman-or-filaman) base URL; unset disables the integration |
| `SPOOLMAN_TIMEOUT_SECONDS` | `10` | Timeout for Spoolman requests |
| `FILAMAN_URL` | unset | [FilaMan](filaments.md#spool-inventory-spoolman-or-filaman) base URL; requires `FILAMAN_API_KEY` |
| `FILAMAN_API_KEY` | unset | FilaMan user API key (spool read and consumption permissions) |
| `FILAMAN_TIMEOUT_SECONDS` | `10` | Timeout for FilaMan requests |
| `SPOOL_INVENTORY` | unset | `spoolman` or `filaman`; required when both URLs are set, otherwise the configured one is used |
| `PRODUCTION_CHANGEOVER_MINUTES` | `15` | Operator time between plates in the [schedule](production.md#schedule) |
| `PRODUCTION_STAFFED_HOURS` | `06:00-22:00` | Server-local hours when plates are confirmed; empty means always |
| `PRODUCTION_DEFAULT_PRINT_MINUTES` | `60` | Assumed duration for files without a slicer estimate |

## Devices

Source: [Device settings](../backend/app/modules/devices/config.py). See [Devices](devices.md).

| Setting | Default | Effect |
| --- | --- | --- |
| `DEVICE_HEARTBEAT_SECONDS` | `60` | Heartbeat interval sent to devices; 10–3600 seconds |
| `DEVICE_OFFLINE_AFTER_HEARTBEATS` | `3` | Missed heartbeats until a device shows as offline; 1–20 |
| `DEVICE_PAIRING_MINUTES` | `10` | Lifetime of a pairing code; 1–60 minutes |
| `DEVICE_PAIRING_POLL_SECONDS` | `3` | How often a device asks for its token while pairing |
| `DEVICE_MAX_PENDING_PAIRINGS` | `20` | Open pairing requests at once; further requests get `429` |

## Celery and monitoring

Source: [workers/config.py](../backend/app/workers/config.py).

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

Source: [notifications/config.py](../backend/app/modules/notifications/config.py).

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

`VITE_API_URL` is the API origin without `/api/v1`; empty means the same origin.
`VITE_BRAND_NAME` sets the frontend brand name (fallback: `Apps`). Both belong in the
frontend build environment, not in API runtime configuration.

`CONTAINER_COMMAND`, `COMPOSE_COMMAND`, and `CONTAINER_SERVICES` are JSON arrays for
container helper scripts; `COMPOSE_PROFILES` is a comma-separated profile list.
They do not start API or worker processes automatically. Actual script defaults and
examples are in the [container helper reference](../backend/README.md#configurable-container-commands).


## Storage integrity

Superusers can run **App settings → Storage → Integrity → Check** to count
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

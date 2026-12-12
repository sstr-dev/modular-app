# Administration

[Documentation](../README.md) · [User guide](user-guide.md) · [Jobs](jobs.md) · [Plugins](../development/plugins.md)

Administration areas beyond users and printers: plugins, datastore, jobs, schedules and workers.

## Plugins and datastore

**Plugins** lists installed extensions. Review and save the configuration, then
start the plugin; `enabled` alone does not confirm successful startup. Its status
must be `running`. On failure, check configuration and backend logs. Stopping does
not delete configuration or stored data.
See [installation and the plugin directory](../development/plugins.md#using-plugins).

**Browse catalog** (in the Install plugin section) opens the plugins of the default
catalog (the `modular-app-plugins` repository on the Forgejo set up under
Settings → Forgejo packages, or the repository URL set there) and of catalogs added with **Manage catalogs** (another Forgejo
repository, or a web server with an index URL and a file URL pattern), with
version, size, license and compatibility. **Install** asks for confirmation,
checks the download against the catalog checksum and installs the plugin
disabled; enable it like any other plugin. See
[plugin catalog](../development/plugins.md#plugin-catalog).

The **Datastore** manages JSON values by namespace and key. Plugins normally use
`plugin.<id>`. Changes affect the extension reading those values. Deleting a
namespace or value deletes data; it does not stop a plugin.

## Jobs, schedules, and workers

**Jobs → Job history** lists general background requests. Click a job ID to open
status, attempts, timestamps, errors, and any result. Details refresh every three
seconds and the list every five seconds. **Redispatch job** is available only for
queued/retrying jobs and preserves attempt limits. It does not rerun a completed job.

**Event rules** connects events to actions. **Schedules** runs jobs at fixed
intervals. A schedule requires a running scheduler and worker.
See [webhooks, cleanup, pause/resume, and failures](jobs.md).

**Workers** shows short-lived technical task/process information. Offline entries
remain visible until the configured retention limit. A Celery task is the execution;
a job is the persistent business request. Not every task has a job record. An
unknown/offline worker does not prove that a job succeeded or failed.

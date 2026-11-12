# User guide

[Documentation](README.md) · [Installation](operations.md) · [Settings](settings.md)

## Getting started and permissions

After signing in, the dashboard shows available applications and recent notes.
Navigation follows your permissions. A missing menu entry does not necessarily
indicate a technical problem; administrators manage users, roles, and additional
permissions. An API key acts with its user's permissions. Personal settings and
API keys are under **Settings**; administrative key management is under
**Admin → API Keys**.

All administration areas are reached through one sidebar entry,
**Administration** (`/administration`): a page of cards grouped into Access,
Printers and System, showing only the areas your permissions allow. The entry
stays highlighted on those pages, and their breadcrumb links back to it. In
this guide, **Admin → …** refers to a card on that page.

| Area | Address | Purpose / access |
| --- | --- | --- |
| Dashboard | `/` | Available apps and notes |
| Administration | `/administration` | Cards for all administration areas you may open |
| Apps | `/applications` | Browse with `apps:read`; protected launches also require app launch permission |
| Notes | `/notes` | Read with `notes:read`, edit with `notes:write` |
| Settings | `/settings` | Your profile, password, and API keys |
| Users / Roles / Permissions | `/admin` | User management for superusers; role management with `admin:rbac_manage` |
| Admin → Apps | `/apps` | `apps:read` and `apps:manage` |
| Admin → Logs | `/logs` | Audit entries with `audit:read` |
| Admin → API Keys | `/keys` | `api_keys:manage` |
| Workers / Jobs / Plugins / Datastore | `/workers`, `/jobs`, `/plugins`, `/datastore` | Active superuser |

## Using and managing apps

Open an app from the catalog or dashboard. Apps can open embedded or externally.
Protected installed apps require valid launch permission; the host page renews
their session while it remains open.

Administrators create catalog entries under **Admin → Apps**. Supported sources
are external URLs, ZIP uploads, GitHub releases, and selected files from a GitHub
repository. For repository files, the selected paths and entrypoint must match.
A catalog entry alone does not install files: run **Install** afterward and check
the installation job. Updates and rollback use the existing app management;
their job history is separate from general jobs.

**Public access** makes installed files available through a direct link without
signing in. **Trusted app content** enables browser storage and Serial/USB
delegation, among other capabilities; same-origin content can access frontend
storage. Enable it only for apps you trust. **Fill available frame space** changes
presentation only.

An app's stored `check_interval` does not currently trigger automatic update checks.
General schedules exist, but a general app update-check handler is not registered yet.

## Notes

New notes are private. Search, titles, tags, and visibility help organize them.
Shared notes can be read with `notes:read` and edited with `notes:write`. Only the
creator can change visibility or delete a note with `notes:delete`. Even superusers
cannot access another user's private notes. If an edit conflicts with another
change, reload the current version before submitting your changes again.

## Plugins and datastore

**Plugins** lists installed extensions. Review and save the configuration, then
start the plugin; `enabled` alone does not confirm successful startup. Its status
must be `running`. On failure, check configuration and backend logs. Stopping does
not delete configuration or stored data.
See [installation and the plugin directory](plugins.md#using-plugins).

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

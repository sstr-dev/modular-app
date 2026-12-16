# Maintenance

[Documentation](../README.md) · [Printers](printers.md) · [Assets](assets.md) · [Notifications](notifications.md)

Recurring maintenance for printers and assets: clean the nozzle every 200
print hours, check the belts every 90 days, check a fan or replace a filter
every 180 days. Each printer and each asset has a **Maintenance** tab; the
**Maintenance** page in the sidebar lists the tasks of all of them.

## Permissions

| Permission | Allows | Default roles |
| --- | --- | --- |
| `maintenance:perform` | **Mark done** a task | user, admin |
| `maintenance:manage` | Add, edit, delete and copy tasks; manage and apply templates | admin |

Seeing tasks follows the object: `printers:read` + `printers:details` for
printers, `assets:read` for assets. Marking a printer task done and releasing
the held printer in the same step also needs `printers:operate`.

## Intervals and due state

| Interval | Printers | Assets |
| --- | --- | --- |
| Print hours | Recorded print time of prints started since the task was last done ([Recorded prints](printers.md#recorded-prints)); prints the application did not record do not count | — |
| Days | Days since the task was last done | Days since the task was last done |

A task with both intervals is due when the first one is reached. It shows
*Due soon* from 90 % of the interval and *Due* from 100 %. *Last done* in the
task form sets the starting point (default: now); leaving it empty when
editing keeps the current one.

**Mark done** restarts the intervals from now. The note is stored with the
task name in the printer log (event `printers.maintenance_done`) or in the
asset [history](assets.md#history).

## Copying tasks and templates

With `maintenance:manage`, the *Maintenance* tab of a printer or asset has
three more buttons:

| Button | Does |
| --- | --- |
| **Copy to…** | Copies the selected tasks to other printers or assets |
| **Save as template** | Saves the selected tasks under a name as a template for printers (or for assets). Saving under an existing name replaces that template's tasks |
| **Apply template** | Adds the tasks of a template of the same kind |

Copied and applied tasks count from now. A printer or asset that already has a
task of the same name (case ignored) keeps its own; the result message counts
it as skipped. Print hours and *Hold the printer when due* only go to printers.
A template keeps the task fields without dates; tasks added from it are not
linked to it, so changing or deleting the template changes no task.

New installations start with templates to adapt (intervals are rules of
thumb, not manufacturer values; none holds the printer):

| Kind | Templates |
| --- | --- |
| Printers | *FDM printer – routine* (plate, nozzle, belts, extruder, fans), *FDM printer – service* (rails, frame, wiring, nozzle and PTFE replacement, firmware), *Multi-material unit*, *Enclosed printer* (carbon filter, chamber fans) |
| Assets | *Filament dry box* (desiccant, seals, hygrometer), *Enclosure / air filter*, *UPS*, *Server / NAS*, *Smoke detector / fire safety* |

They are added by a database migration, which skips a template whose name
already exists; edit, rename or delete them like your own.

The *Templates* tab of the **Maintenance** page lists all templates: **Apply…**
to several printers or assets at once, rename, delete. To change a template's
tasks, apply it to an object, adjust the tasks there and save them under the
same name.

## Linked printers and assets

When a printer is recorded as an asset (see
[Printers, stations and agents](assets.md#printers-stations-and-agents)), both
keep their own tasks: the printer's tasks with print hours and holding, the
asset's tasks in days (for example the enclosure filter). Each *Maintenance*
tab also lists the tasks of the other side under *Tasks of the linked asset*
or *Tasks of the linked printer*, with **Mark done**; editing happens on the
other side's tab. The list appears only with read access to the other side.

## Overview page

**Maintenance** in the sidebar (shown with printer details or asset access)
lists the tasks of all active printers and of assets in use, most urgent
first: by default those that are *Due* or *Due soon*. Filter by status (*Due*,
*All tasks*) and by printers or assets; the filters are part of the address.
The name links to the object's *Maintenance* tab, **Mark done** works as there.
Only objects the user may see are listed. The page refreshes every minute.

## Reminders and holding printers

An hourly check in the API process sends one notification per due period:
`printers.maintenance_due` or `assets.maintenance_due`
([notifications](notifications.md#events)). Marking the task done or changing
it starts a new period. Retired and disposed assets and decommissioned
printers are not checked.

Printer tasks can **hold the printer when due** (reason *Maintenance due:
<task>*). While such a task is due, automatic
[production](production.md#automatic-dispatch) dispatch skips the printer even
if it was released, for example by confirming a plate; manual dispatch is
still possible. Printers with a due task appear under *Needs attention* on the
[fleet overview](printers.md#fleet-overview).

## Backup and limits

Printer tasks are part of the [printer backup](printers.md#backup-and-restore);
asset tasks and templates are not. Intervals apply to the whole printer (no per-tool tasks
yet). At most 100 tasks per printer or asset.

API: `GET /maintenance/tasks?status=due&status=soon&kind=printer` (overview),
`GET|POST /maintenance/printers/{printer_id}/tasks`,
`GET /maintenance/printers/{printer_id}/linked-tasks`,
`GET /maintenance/assets/{asset_id}/linked-tasks`,
`GET|POST /maintenance/assets/{asset_id}/tasks`,
`PUT|DELETE /maintenance/tasks/{task_id}`, `POST /maintenance/tasks/{task_id}/done`,
`POST /maintenance/tasks/copy`, `GET|POST /maintenance/templates`,
`PUT|DELETE /maintenance/templates/{template_id}`,
`POST /maintenance/templates/{template_id}/apply`.

## Related Documents

- [Printers](printers.md)
- [Assets](assets.md)
- [Events](../reference/events.md)

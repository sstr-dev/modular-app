# Production

[Documentation](../README.md) · [Printers](printers.md) · [Events](../reference/events.md)

Production planning distributes many plates of the same parts across a printer
farm. It builds on [print files](print-files.md), the
[filament library](filaments.md#filament-library) and printer hold/release.
Reading requires `printers:read`; changes, dispatching and confirmations require
`printers:operate`.

## Concepts

| Term | Meaning |
| --- | --- |
| Project | A production run with status *draft*, *active*, *paused* or *completed*, a priority (lower first), optional printer group and required material/color, and automatic dispatch on or off |
| Part | A component with a target quantity and the number of good parts produced. Attach one print file per printer model; files without a model fit every printer |
| Plate (dispatch) | One print of a part on one printer: *sending* → *printing* → *awaiting confirmation* → *completed*, or *failed*/*cancelled* |

A part's **remaining quantity** is target minus completed minus plates in
progress (their `parts_per_plate`). Plates are never split: the last plate can
exceed the target.

## Operator confirmation

Every plate ends with the printer **held**. Confirm the number of good parts on
the printer page, the project page or **Projects → Plates in progress**; this
credits the part and releases the printer for the next plate. A failed or
cancelled print also holds the printer so someone checks it. Confirmation is
also possible while a plate still shows *sending* or *printing*, for prints whose
end was not reported (e.g. the agent was offline). Corrections to a part's
completed quantity are possible in the part editor; reaching all targets
completes the project, lowering a count below a target reactivates it.

*Cancel dispatch* stops counting a plate but does not stop the printer; use
*Cancel print* on the printer for that.

## Automatic dispatch

For active projects with automatic dispatch, the backend fills printers that are
active, not held, online, idle, without a production plate and without a due
[maintenance task that holds the printer](maintenance.md#reminders-and-holding-printers). For each printer,
projects are tried by priority; the first part with remaining quantity and a
fitting file is sent. Conditions:

- the project's printer group, if set, equals the printer's group;
- the project's material and color, if set, equal the printer's loaded filament;
- a part file's printer model matches the printer model (or the file has none).

Dispatch runs after a confirmation or release, after recommissioning or a
filament change, when projects or parts change, every 60 seconds, and on
**Dispatch now**. It needs `<provider>.print_file` in the agent instance's
allowed actions. Agents download files from `PRINT_FILES_PUBLIC_URL`, or from the
address operators last used in this API process; set the setting for reliable
unattended dispatch.

Printing is linked to a plate when the printer reports the dispatched file name.
Prints started by hand are recorded as usual but not counted for production.

## Schedule

**Schedule** projects the next 24 hours to 7 days per printer by replaying the
dispatch rules against a simulated clock. Nothing is reserved; it is a
prediction. Only active projects with automatic dispatch are projected.

- A printing printer is busy until its live remaining time ends (or the default
  duration without an estimate).
- After every plate, the operator step (`PRODUCTION_CHANGEOVER_MINUTES`) follows;
  outside `PRODUCTION_STAFFED_HOURS` it waits for the next staffed window. Printing
  overnight is fine, only confirmation waits.
- Held printers and plates awaiting confirmation start with an operator step.
- Printers without live data, in error or unknown states are not projected.
- Files without a slicer estimate assume `PRODUCTION_DEFAULT_PRINT_MINUTES`.
- Filament changes and failed prints are not predicted.

Projected completion per project is the end of its last projected plate, or
"not scheduled within the horizon" when capacity runs out.

## Events

`production.dispatched`, `production.dispatch_failed`,
`production.awaiting_confirmation`, `production.print_confirmed`,
`production.part_completed` and `production.project_completed` carry project,
part, printer, plate and quantities. Use them in [event rules](jobs.md), e.g. a
webhook on `production.awaiting_confirmation` to call an operator.

## API

| Endpoint | Purpose |
| --- | --- |
| `/api/v1/production/projects` | List (`status`), create; `/{id}` read, update, delete |
| `/api/v1/production/projects/{id}/parts` | Add a part (`file_ids`) |
| `/api/v1/production/parts/{id}` | Update (`completed_qty` correction, `file_ids`), delete |
| `/api/v1/production/parts/{id}/dispatch` | `POST {printer_id, file_id?}` send one plate now |
| `/api/v1/production/dispatches` | List (`project_id`, `printer_id`, `active`) |
| `/api/v1/production/dispatches/{id}/confirm` | `POST {good_qty, release}` |
| `/api/v1/production/dispatches/{id}/cancel` | Stop tracking a plate |
| `/api/v1/production/run` | Dispatch to idle printers now |
| `/api/v1/production/schedule` | Projection per printer and project completion (`hours`, 1–168) |

# Print Lifecycle

[Documentation](../README.md) · [System overview](system-overview.md) · [Printers](../guide/printers.md)

The API process records prints from the live state reports of the agents in
its own database. Every state change publishes a domain event; the end of a
print triggers costs, filament booking, media and, depending on settings,
production hold and automatic switch-off.

```mermaid
stateDiagram-v2
    [*] --> printing: printer reports printing or paused
    printing --> paused: paused
    paused --> printing: resumed
    printing --> completed: completed
    printing --> cancelled: cancelled
    printing --> failed: printer error
    paused --> cancelled: cancelled
    printing --> interrupted: new file name, or standby without final state
    paused --> interrupted: new file name, or standby without final state
    completed --> [*]
    cancelled --> [*]
    failed --> [*]
    interrupted --> [*]
```

## Overview

- A print starts when a printer reports `printing` (or `paused`) and ends with
  `completed`, `cancelled` or `failed`. A new file name or standby without a
  final state closes it as `interrupted`.
- Progress-only updates are written at most every 30 seconds.
- History lives in SQL, so it survives Redis restarts. Prints while the backend
  or agent is down are not recorded; Moonraker history can be loaded on request.
- Each transition publishes `printers.print_*`; `print_failed` also covers
  interrupted prints.

## When a Print Ends

```mermaid
flowchart TB
    ended["Print closed<br/>completed, failed, cancelled, interrupted"]
    event["Domain event printers.print_*"]
    costs["Costs<br/>material, energy, machine hours"]
    usage["Filament usage per tool<br/>booked to the spool inventory"]
    media["Snapshot and timelapse<br/>if a camera is set"]
    production["Production plate<br/>printer held for confirmation"]
    power["Automatic switch-off<br/>completed, delay passed, hotends cool"]
    notify["Notifications and event rules"]
    low["printers.spool_low<br/>when a booking reaches the threshold"]

    ended --> event
    ended --> costs
    ended --> usage
    ended --> media
    ended --> production
    ended --> power
    event --> notify
    usage --> low
    low --> notify
```

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Print tracker | `app/modules/printers/history/` | Opens and closes recorded prints from live reports |
| Costs and energy | `app/modules/printers/power/` | Cost per print, smart-plug energy, automatic switch-off (checks once a minute) |
| Usage booking | [`printers/inventory/usage.py`](../../backend/app/modules/printers/inventory/usage.py) | Slicer usage per tool, scaled by measured length, booked once per print, background retry of failed bookings |
| Camera capture | `app/modules/printers/camera/capture.py` | End-of-print snapshot and timelapse |
| Offline watch | [`printers/offline_watch.py`](../../backend/app/modules/printers/offline_watch.py) | `printers.offline` after five minutes without connection while printing |
| Production runner | `app/modules/production/` | Links the print to a plate and holds the printer |

## Guarantees and Limits

- Filament usage is evaluated once per print. Failed bookings are retried in
  the background (`PendingUsageRetry`: first after 5 minutes, then with a
  growing delay up to 6 hours, at most 10 attempts within 7 days). Each booking
  carries a marker (`[modular-app <print> T<tool>]`); when an earlier attempt
  may have arrived, the retry first looks for it. Spoolman cannot be checked,
  so such bookings wait for a manual retry. Printing is never affected by the
  inventory.
- Automatic switch-off happens once per print, only for completed prints
  unless configured otherwise, and only with a live temperature reading.
- CSV-imported prints get costs but are never booked to the spool inventory.

## Related Documents

- [Printers → Recorded prints](../guide/printers.md#recorded-prints)
- [Costs, energy and smart plugs](../guide/costs-energy.md)
- [Spool inventory](../guide/filaments.md#spool-inventory-spoolman-or-filaman)
- [Cameras](../guide/cameras.md)
- [Production dispatch](production-dispatch.md)
- [Events and notifications](events-and-notifications.md)

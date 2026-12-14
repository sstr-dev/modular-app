# Production Dispatch

[Documentation](../README.md) · [System overview](system-overview.md) · [Production](../guide/production.md)

Projects describe what to produce; the production runner in the API process
fills free printers with plates and holds each printer after a plate until an
operator confirms the good parts.

```mermaid
stateDiagram-v2
    [*] --> sending: runner sends the part file
    sending --> printing: printer reports the dispatched file
    printing --> awaiting_confirmation: print completed
    printing --> failed: print failed
    printing --> cancelled: print cancelled
    sending --> cancelled: cancel dispatch
    awaiting_confirmation --> completed: operator confirms good parts
    failed --> [*]: printer held for a check
    cancelled --> [*]
    completed --> [*]: printer released
```

## Overview

- **Project → part → plate:** a part has a target quantity and one print file
  per printer model; a plate is one print of a part on one printer.
- **Remaining quantity** is target minus completed minus plates in progress.
  Plates are never split.
- **Every plate ends with the printer held.** Confirming credits the part and
  releases the printer; a failed or cancelled print also holds it.
- Prints started by hand are recorded but not counted for production.

## Dispatch Decision

```mermaid
flowchart TB
    trigger["Trigger<br/>confirmation, release, filament change,<br/>project change, every 60 s, Dispatch now"]
    printers["Free printers<br/>active, not held, online, idle, no plate,<br/>no due holding maintenance"]
    projects["Active projects with automatic dispatch<br/>by priority"]
    fit{"Group, material and colour match?<br/>Part left and file for the printer model?"}
    send["Send file through the agent<br/>(provider.print_file allowed)"]
    next["Next project"]

    trigger --> printers
    printers --> projects
    projects --> fit
    fit -->|"yes"| send
    fit -->|"no"| next
    next --> fit
```

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Production module | `app/modules/production/` | Projects, parts, plates, schedule |
| Production runner | started in the lifespan (`main.py`) | Dispatch loop in the API process |
| Print files | `app/modules/printers/files/` | Part files; agents download from `PRINT_FILES_PUBLIC_URL` |
| Agent command | `<provider>.print_file` | Sends and starts the file on the printer |

## Related Documents

- [Production](../guide/production.md): concepts, confirmation, schedule, API
- [Print lifecycle](print-lifecycle.md): how a print is recognised and closed
- [Printer agent pattern](printer-agent-pattern.md): commands to printers

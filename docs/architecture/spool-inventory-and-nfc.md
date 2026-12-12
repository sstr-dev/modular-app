# Spool Inventory and NFC

[Documentation](../README.md) · [System overview](system-overview.md) · [Filaments](../guide/filaments.md)

Spools live in exactly one inventory: FilaMan or Spoolman when configured,
otherwise the built-in local inventory. NFC tags identify a spool or a
filament profile; they are read by agent readers and spool stations and
resolved by the server.

```mermaid
flowchart TB
    start["Inventory in use"]
    configured{"FilaMan or Spoolman<br/>configured?"}
    both{"Both configured?"}
    pick["SPOOL_INVENTORY selects one<br/>(startup fails without it)"]
    external["External inventory<br/>leads spools, filaments, weights"]
    local["Local inventory<br/>spools in the app database"]
    outage["Outage: cache marked stale,<br/>usage kept pending,<br/>no switch to local"]

    start --> configured
    configured -->|"yes"| both
    configured -->|"no"| local
    both -->|"yes"| pick
    both -->|"no"| external
    pick --> external
    external -.-> outage
```

## Overview

- A configured external inventory always takes precedence and stays the source
  of truth; the app keeps only references and a display cache.
- Outages never switch to the local inventory and never affect printing.
  Switching inventories is an explicit action with a spool mapping.
- Usage is booked per printer tool after a print (see
  [Print lifecycle](print-lifecycle.md)); weighing sends a measurement and the
  inventory subtracts the tare.

## NFC Scan

```mermaid
sequenceDiagram
    participant Tag
    participant Reader as Agent reader or station
    participant API as API process
    participant Redis
    participant UI as Browser

    Tag->>Reader: Placed on the reader
    Reader->>API: nfc.tag event (agent) or POST /nfc/device-scans (station)
    API->>API: Detect format, resolve owner<br/>(UID assignment, spool id, profile)
    API->>Redis: Store scan (last 50, one day), publish invalidation
    API-->>Reader: Display data for stations (spool, colour, rest, or unknown)
    API-->>UI: Scan over the live connection
    UI->>API: Assign, weigh or load on a printer tool (operators)
```

## Core Building Blocks

| Block | Where | Role |
| --- | --- | --- |
| Inventory selection | [`printers/inventory/__init__.py`](../../backend/app/modules/printers/inventory/__init__.py) | `mode()`: external inventory or `local` |
| Providers | `printers/inventory/filaman.py`, `spoolman.py`, `local.py` | Spool lists, usage, measurements |
| Tag formats | `printers/nfc/formats.py`, `ndef.py` | OpenPrintTag (NFC-V), OpenSpool and FilaMan (NTAG); new formats register here |
| UID assignments | FilaMan spool RFID fields, otherwise table `tag_binding` | One owner per UID |
| Scan store | Redis | Recent scans for all API processes; without Redis actions still work but scans are not shown |
| Readers | Agent `nfc` module (PC/SC), spool station (PN532) | Read and write, only changed blocks, bound to the UID just read |

## Related Documents

- [Filaments, spools and NFC](../guide/filaments.md): profiles, tag formats, readers, inventory
- [Printer agent pattern](printer-agent-pattern.md): the `nfc` module on agents
- [Device station pattern](device-station-pattern.md): station scans and signed tag writes

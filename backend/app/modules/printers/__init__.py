"""Printer farm module.

Top level (shared by all parts): `models`, `schemas`, `wire` (agent contract,
mirrored in `agent/printers.py`), `config` / `settings`, `agent_config`,
`service` (printers, agent commands, control), `router` (printer CRUD),
`operations` (log, hold/release, material, spool), `backup`, `importer`
(printer CSV), `offline_watch`.

Subpackages by domain:

- `dashboard`: printer overview, fleet statistics, live updates (JSON-RPC)
- `history`: print tracking, imports (printer, CSV), exports
- `files`: print file library and slicer metadata
- `materials`: filament library and filament profiles
- `inventory`: Spoolman / FilaMan spools, usage booking, weights
- `power`: energy measurement, print costs, automatic power-off
- `nfc`: tag formats, agent readers, UID assignments, scans
"""

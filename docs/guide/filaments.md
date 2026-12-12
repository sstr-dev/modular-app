# Filaments, spools and NFC tags

[Documentation](../README.md) · [Printers](printers.md) · [Agents](agents.md)

## Filament library

Superusers maintain materials and colors (with optional hex swatch) under
**Administration → Filament library**. Operators (`printers:operate`) record the loaded
filament in a printer's *Material* tab; values must exist in the library and the
change is logged (`printers.material_changed`). Printers store names, so deleting
a library entry does not change printers until their filament is edited again.
This is manual bookkeeping, separate from material slots reported by the printer.

### Filament profiles

**Filament profiles** on the same page hold print settings per filament product:
manufacturer, material, color, diameter, density, nozzle/bed/chamber
temperatures, fan range, drying, max volumetric speed, flow ratio, pressure
advance, spool weights and price per kg (`/api/v1/filament-profiles`; read with
`printers:read`, changes by superusers). They are the basis for NFC tags and
slicer presets.

- **Without a spool inventory** profiles are local and created in the app.
- **With FilaMan or Spoolman** the inventory leads: *Sync* caches its filaments
  as profiles (filaments deleted there are removed), new filaments are created
  there. Editing a field the inventory stores writes it there first; fields it
  does not store (e.g. drying or pressure advance with Spoolman, notes) are kept
  locally and survive syncs. Manufacturer and color are relations in FilaMan
  (manufacturer in Spoolman) and are changed there. Both store the price per
  spool, so the price per kg needs the filament weight. Spoolman stores one
  temperature each, mapped to the upper bound.

**Profiles on printers and in costs.** Each printer tool has a filament
profile. With an inventory it follows the assigned spool: the spool's filament
selects its synced profile (sync first; spools assigned before syncing are
linked when their next print is recorded). Without an inventory, or to
override, choose it in the printer's *Material* tab next to material and color.
Each recorded print stores the tool's profile in its filament usage, and the
cost uses the profile's price per kg, density and diameter, falling back to the
material's values and the cost defaults. The spool list shows each spool's
profile.

#### FilaMan custom fields

FilaMan filaments can carry values in custom fields instead of the standard
fields (e.g. `spoolman_extra.default_temp_c` = `[255,275]` after FilaMan's
Spoolman import). The setting **FilaMan custom fields** (spool inventory, group
FilaMan) maps them: `field=path` pairs separated by `;`, where `field` is a
profile field or `nozzle_temp` / `bed_temp` (ranges as `[min,max]`, `min-max`
or a single upper value) and `path` the dotted custom field key. Default:
`nozzle_temp=spoolman_extra.default_temp_c; bed_temp=spoolman_extra.default_bed_temp_c;
drying_temp=drying_temp; max_volumetric_speed=max_volumetric_speed;
sku=article_number; notes=comment`.

- **Sync** fills empty profile fields from the mapped custom fields; standard
  fields always win. `notes` only fills empty local notes (FilaMan has no notes
  field).
- **Fill from custom fields** (spool inventory, superusers) copies the mapped
  values into empty FilaMan standard fields after a preview and confirmation,
  then syncs the profiles. Existing standard values are never replaced. API:
  `POST /spool-inventory/custom-fields/fill?apply=false|true`.

### NFC tags (OpenPrintTag, OpenSpool, FilaMan)

Profiles can be written to and read from NFC tags in two formats:

- [OpenPrintTag](https://specs.openprinttag.org): CBOR on NFC-V tags (ICODE
  SLIX2), many fields; matched to profiles by material UUID.
- [OpenSpool](https://openspool.io): a small JSON record (material, color,
  brand, nozzle temperatures), usually on NTAG215/216. Matched to profiles by
  brand, material and color (brand `Generic` counts as no brand).

**FilaMan tags** name a spool instead of a profile, the way FilaMan stations
write them: one JSON record (`application/json`) on NTAG213/215/216 with
`spool_id` first (a string, FilaMan's spool id; older tags use `sm_id`), and
optionally the OpenSpool fields, so OpenSpool readers understand the tag too.
Storage location tags hold `{"location_id": <n>, "spool_id": "0"}`. Reading
shows the spool (looked up in FilaMan when it is the spool inventory) or the
location, and the extended data like OpenSpool; JSON without spool or location
stays OpenSpool. **Write spool tag** in a spool's actions (FilaMan inventory,
`printers:operate`) writes the spool id plus material, color, brand and nozzle
temperatures of the spool's profile (left out when the tag is too small) and
also stores the tag UID in one of the spool's two RFID fields in FilaMan, as
FilaMan stations do. FilaMan tags are not offered for profiles.

The containers are shared (`printers/nfc/ndef.py`): NFC Forum Type 5 (ISO 15693,
CC in block 0) and Type 2 (NTAG, CC in page 3, data from page 4). Formats are
registered in `printers/nfc/formats.py`; a new format implements `matches`,
`decode`, `image` and `preview` there.

- **Tag** (NFC icon on a profile) picks the format and tag size, shows the
  fields that are written, the space used and missing recommended values, and
  downloads the data: OpenPrintTag as tag image (`.bin`, from the capability
  container; SLIX2 312 bytes by default), OpenSpool as the JSON payload (write
  it as MIME record `application/json` with an NFC app). For OpenPrintTag, fan,
  flow ratio, pressure advance and price are not part of the specification; the
  main section holds brand, material type and name (incl. color), color,
  density, diameter, temperatures, drying, weights and article number, and an
  empty auxiliary region is reserved for printers' usage data.
- **Read tag dump** accepts a binary image, a hex dump or a Flipper NFC file
  (NFC-V `Data Content:` or NTAG `Page N:` lines), detects the format and shows
  all fields, usage data (remaining weight), links and unknown keys. For
  OpenPrintTag, the material UUID is derived from brand and material name, so a
  profile with the same manufacturer, name and color as the manufacturer's tag
  matches it. Without an inventory, a profile can be created from the tag.

API: `GET /filament-profiles/tag-formats`,
`GET /filament-profiles/{id}/tags/{format}[/download]?capacity=`,
`POST /filament-profiles/tags/read` (`printers:read`).

#### NFC reader on an agent

A PC/SC reader next to an agent (tested target: HID OMNIKEY 5422) reads and
writes tags directly. On Linux the agent needs the `pcscd` service (packages
`pcsclite`, `ccid`); no Python package is required. The module is optional: it only starts
for a configured `nfc` instance and loads the PC/SC library on first use. In
containers use the `agent-nfc` image and mount the host's `/run/pcscd` (the
reader stays on the host's pcscd; with a polkit-enabled pcscd, e.g. on Arch,
rootful containers may need a polkit rule). Add an instance to the
agent configuration:

```json
{"id": "<uuid>", "name": "Omnikey", "plugin": "nfc",
 "allowed_actions": ["nfc.read", "nfc.write"],
 "config": {"reader": "", "poll_interval": 0.5}}
```

`reader` is part of the reader name (empty picks the first contactless reader,
e.g. `5422CL`); `poll_interval` reports placed/removed tags as `nfc.tag` events
(0 disables). **Read tag** in the filament library decodes the tag on the
reader; **Write to tag** in a profile's tag dialog (`printers:operate`) writes
the profile in the selected format. The tag type comes from the reader's ATR
(ISO 15693, NTAG / Ultralight, MIFARE Classic). Writing reads the tag first,
asks before replacing existing data, writes only changed blocks bound to the
UID just read, verifies each block and is recorded in the audit log. On Type 5
tags the image starts at block 0 with a new CC and may use the memory minus 8
bytes (SLIX2: 312 bytes); OpenPrintTag needs at least 64 bytes (ICODE SLIX-L is
refused). On NTAG tags only the data area declared in the CC is written (from
page 4); UID, CC, lock and configuration pages are never touched, and the
reader's `block_size` must be 4. OpenPrintTag is not written to NTAG (the
specification requires NFC-V). MIFARE Classic tags need authentication and are
reported as unsupported.
API: `GET /nfc/readers`, `POST /nfc/{instance_id}/read`,
`POST /nfc/{instance_id}/write` (`profile_id` and `tag_format`, or
`tag_format: "filaman"` with `spool_id`).

A paired **spool station** (firmware 0.7.0 or newer) is a reader as well: it
reads and writes NTAG213/215/216 with its PN532 the same way (signed requests,
see [Devices](devices.md#server-requests-to-the-device)); MIFARE Classic tags
only by UID.

#### Tag assignment (ID tags)

Any tag can be assigned to a spool or a filament profile by its UID, also tags
without room for filament data (ICODE SLIX-L) or with unreadable memory
(MIFARE Classic, which needs authentication: it is read as "ID tag"). **Read
tag** shows the assignment and, with `printers:operate`, assigns or removes it.
A UID has one owner; assigning moves it.

- With **FilaMan**, spool assignments are stored in the spool's own RFID fields
  (`rfid_uid`, `rfid_uid_2`, two per spool), so FilaMan stations recognise the
  same tags; UIDs are compared without separators (`04:A1:..` = `04A1..`).
- With **Spoolman** (no tag field) and for profile assignments, the app keeps
  them in its `tag_binding` table (part of the printer backup).
- An unreachable inventory is shown as a warning; reading the tag still works.

UIDs are hex without separators; ISO 15693 UIDs MSB first (`E0...`).
API: `GET|PUT|DELETE /nfc/tags/{uid}` (`printers:read` / `printers:operate`;
assignments are audited).

#### Scan actions

A tag placed on an agent's reader (`nfc.tag` event, `poll_interval` > 0) is
resolved to its spool or profile and stored in Redis (last 50 scans, one day),
so every API process sees it. While a reader is online, the app (any page)
receives new scans over the live connection (JSON-RPC `nfc.scans.subscribe`;
Pub/Sub carries only an invalidation) and opens a dialog with the owner, assign
and weigh actions; without the live connection it polls every 5 seconds. Scans
from before the page was opened, and scans during an explicit **Read tag** /
**Write to tag**, open no dialog. **Scan actions** in the filament library
(operators) assigns scanned tags at a reader to a printer tool right away: the
spool via the tool's spool assignment (printer log, as in the *Material* tab), a
profile as loaded filament. Without Redis the action still runs, but scans are
not shown. API: `GET /nfc/scans?after=`, `GET /nfc/reader-actions`,
`PUT /nfc/reader-actions/{instance_id}`.

A paired [spool station](devices.md) reports tags the same way
(`POST /nfc/device-scans` with its device token): the scan opens the same
dialog, with the station's name as reader, and the station shows the answer on its
display (spool or profile with colour, material and remaining weight, or
*Unknown tag*). Stations have no scan action; assign unknown tags from the scan
dialog. The app listens for scans while an agent reader **or** a station is
online (`GET /nfc/stations`).

**Recent scans** in the filament library lists the scans of the last 24 hours
(readers and stations, newest first) with owner, reader, time and UID; **Open**
shows the same dialog as a live scan, e.g. to assign or weigh a missed one.


## Spool inventory (Spoolman or FilaMan)

One spool inventory can be connected: [Spoolman](https://github.com/Donkie/Spoolman)
(`SPOOLMAN_URL`, e.g. `http://spoolman:7912`) or
[FilaMan](https://github.com/Fire-Devils/filaman-system) (`FILAMAN_URL`, e.g.
`http://filaman:8000`, plus `FILAMAN_API_KEY`, a user API key from FilaMan's
profile with spool read and consumption permissions). With both URLs set,
`SPOOL_INVENTORY` (`spoolman`/`filaman`) selects one; otherwise startup fails.
The filament library page shows the inventory's status and active spools, and
superusers can **Import materials and colors** from its filaments into the
library (existing entries are kept).

Operators assign a spool to each printer tool in the printer's *Material* tab.
When the print tracker closes a print (completed, failed or cancelled), usage is
evaluated once per print and booked per tool:

- **Source:** the slicer's usage per tool, from the printed `.bgcode` file's
  metadata reported by the PrusaLink agent, otherwise from the uploaded
  [print file](print-files.md#print-files) with the same file name. A length measured by the printer
  (Moonraker) scales it; otherwise completed prints count fully and others by
  progress. Without a print file, a measured length goes to tool 0 of
  single-tool printers; multi-tool printers then log that the split is unknown.
- **Booking:** Spoolman receives lengths (`PUT /api/v1/spool/{id}/use`). FilaMan
  books grams (`POST /api/v1/spools/{id}/consumptions`); lengths are converted
  with the spool's filament diameter and density, and without them nothing is
  booked.
- Recorded prints list each tool's amount and spool. Failed bookings are marked
  and noted in the printer log, and the API process retries them in the
  background: first after 5 minutes, then with a growing delay up to 6 hours,
  at most 10 attempts and only for prints of the last 7 days. Each booking note
  carries a marker (`[modular-app <print> T<tool>]`); when an earlier request
  may have arrived, FilaMan is checked for the marker first, so nothing is
  counted twice. Spoolman cannot be checked, so such bookings wait for a manual
  retry. Printing is never affected.
- **Failed bookings** of the last 500 recorded prints are listed below the
  spool list. **Retry** (operators) sends one booking again, only if it was
  never booked; **Dismiss** removes it from the list when the inventory already
  shows the usage (a request whose answer was lost could otherwise book twice).
  API: `GET /spool-inventory/pending-usage`,
  `POST /spool-inventory/pending-usage/{job_id}/{tool}/retry|dismiss`.

**Weighing:** the scale icon in the spool list (or on a scanned tag) takes the
spool's gross weight (filament + empty spool). The preview shows the remaining
weight now and after (gross minus the inventory's empty spool weight); **Save**
sends it to the inventory, which subtracts the tare itself: FilaMan
`POST /api/v1/spools/{id}/measurements` (`measured_weight_g`; the API key's user
needs `spool_events:create_measurement`), Spoolman
`PUT /api/v1/spool/{id}/measure` (`weight`). Without a known empty spool weight
nothing is saved. Measurements are audited (`inventory.spool_measured`). API:
`POST /spool-inventory/spools/{id}/measurement` (`apply: false` = preview,
`source: manual|scale`).

Assignments remember their inventory; after switching inventories they are kept
but ignored until reassigned. Do not assign a spool when Moonraker already reports
usage to Spoolman itself, or usage is counted twice. Usage is per tool, not per
CFS slot. FilaMan's Spoolman-compatible API is read-only and therefore not used.

**Low stock:** a spool is marked *Low* (spool list, dashboard cards) once its
remaining weight reaches its threshold, and `printers.spool_low` is sent once
when a booked print takes it there. The threshold is, in this order: the spool's
own value (*Low at* in the spool list, operators; empty inherits), the material's
value in the filament library, or *Low-stock threshold* in the spool inventory
settings (default 100 g). 0 disables the warning. Own values are stored per
inventory and spool id and included in the printer backup.

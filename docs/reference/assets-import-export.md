# Asset import, export and API

[Documentation](../README.md) · [Assets](../guide/assets.md) · [Asset model](../architecture/asset-model.md)

File formats for exporting and importing asset data, and the asset API.

## Export and import

**Export** (button on the asset list and on Locations, Companies and People)
writes CSV or Excel (.xlsx). The asset export follows the current filters and
adds one column per custom field (of the filtered type, or of all types).
Cells starting with `=`, `+`, `-` or `@` are prefixed with `'` so spreadsheets
do not run them as formulas.

**Import** (button on the asset list, needs `assets:write`) reads CSV
(comma, semicolon or tab), Excel (.xlsx, first or chosen sheet; no `.xls`
or `.xlsm`), YAML or JSON, up to 5 MiB and 5000 rows. Choose **File** or
**Paste text** (CSV, YAML or JSON); YAML/JSON is a list of entries whose keys
are the columns, e.g. `- {Name: UPS-1, Model: Eaton 3S 550, Location: Office}`:

1. Choose the asset type and the file and read it.
2. Assign a field to each column. Headers that match a field name or custom
   field (also the headers of an export) are assigned automatically.
3. Choose how existing assets are found (asset tag, serial number, hostname
   or a custom field such as a Zigbee IEEE address), whether they are updated
   or skipped, the status of new assets, and whether missing locations,
   models, companies and people are created. Locations are given as paths
   (`House / Office`); missing levels are created.
4. **Dry run** shows what would be created or updated and the errors per row;
   **Import** then writes the rows. Rows with errors are skipped, the others
   are imported.

Values are converted: numbers with comma or point (`1,5`, `1.234,56`), yes/no
also as `ja`, `x`, `1`, dates as `YYYY-MM-DD` or `DD.MM.YYYY`, choices
case-insensitively, multiple choices separated by `,`, `;` or `|`. Imported
changes appear in the asset history with the source *import*; imports also
set the status directly (without the lifecycle rules). Mapping and options can
be saved as a **profile** for the next import of the same list. Large imports
run in the request (no background job yet).

### Locations, companies and people

**Import** on Locations, Companies and People (needs `assets:write`) takes a
CSV, Excel, YAML or JSON file, or pasted CSV, YAML or JSON (**Insert example**
shows the format). **Check** shows what would happen without saving;
**Import** saves.

- Columns as in the export (`Path`, `Kind`, `Operated by`, `Roles`,
  `Support email`, …) or the field keys (`support_email`); custom fields by
  label or key. Unknown columns are reported and ignored.
- Locations are matched by path (`Home / Office / Rack 1`, missing levels are
  created), companies by name, people by email, else by name. Companies named
  in *Operated by* or *Company* are created when missing.
- Existing entries are updated; empty cells keep the stored value. Nothing is
  deleted. An export can be imported again unchanged.

YAML/JSON is a list of entries, e.g.
`- {path: Home / Office, kind: room}` or `- {name: Alex, email: alex@example.com}`.

### Asset types and models (YAML)

**Types & models → Export** writes all asset types with their custom fields
and models as YAML or JSON; **Import** (needs `assets:manage`) reads the same
format from a file or pasted text. **Insert example** fills in a suggested set
of types (3D printer, spool station, server, rented root server, virtual
machine, network device, IoT device, monitor, …).

```yaml
types:
  - key: printer_3d          # lower case, letters, digits, _
    name: 3D printer
    category: peripheral     # computer, virtual, peripheral, network, iot, enclosure, other
    fields:
      - {key: nozzle_mm, label: Nozzle, type: number, unit: mm, default: 0.4}
      - {key: kinematics, label: Kinematics, type: select, options: [CoreXY, Bedslinger]}
    models:
      - {name: K1C, manufacturer: Creality, defaults: {kinematics: CoreXY}}
```

Types are matched by key, models by type and name. Fields in the file are
added or replace the field with the same key; fields not mentioned stay
(remove them in the form). Missing manufacturers are created. Each type is
checked on its own: one with errors is skipped and reported, the others are
imported.

The same file carries the custom fields of the other records under
`field_sets:` (export and import), keyed by `company`, `person`, `location`,
`license`, `consumable_item`, `contract` and `service`:

```yaml
field_sets:
  service:
    - {key: port, label: Port, type: number}
```

### Services (YAML)

**Services → Export / Import** (import needs `assets:write`) reads and writes
services with their relations:

```yaml
services:
  - key: redis
    name: Redis
    kind: technical
    deployment: container
    container_image: redis:7
    runs_on: {asset: Unraid}          # asset by asset tag, hostname or name
  - key: netbox
    name: NetBox
    depends_on: [redis, {service: db, note: postgres}]
    part_of: documentation            # services by key (same environment)
```

- Services are matched by key and environment; fields left out keep their
  stored values. `owner` is a person's email or name, `product` a software
  product name.
- Relations are listed per kind (`runs_on`, `depends_on`, `connected_to`,
  `routes_through`, `powered_by`, `backed_up_by`, `part_of`, `member_of`) and
  may point to services further down in the file. `required` and `note` can be
  set per relation. They are added, never removed; existing ones are skipped,
  cycles are refused. An ambiguous asset name is reported (use the asset tag).
- The export contains the relations that start at a service; relations that
  start at an asset (e.g. *Server is backed up by Backup*) are not exported.

### Consumables

**Consumables → Export / Import** uses CSV, Excel, YAML or JSON with the
columns of the export: `Name`, `Category`, `Unit`, `Minimum stock`,
`Part number`, `Manufacturer`, `Supplier`, `Unit price`, `Currency`, `Notes`,
custom fields, and one `Stock: <location path>` column per location (YAML:
`stock: {Home / Store: 10}`).

- Consumables are matched by part number, else by name; empty cells keep the
  stored value. Missing locations and companies are created.
- A stock value is the counted stock at that location: a difference is booked
  as an inventory correction (note *Import*), so the history stays complete.
  The low-stock notice is not sent by the import; it follows the next booking.

## API

All endpoints are under `/api/v1/assets` (see the API docs in development). The
asset list supports search (`q`: name, asset tag, serial number, hostname),
filters (`type_id`, `status`, `location_id`, `person_id`, `parent_id`,
`manufacturer_id`), sorting
and paging. `GET /assets/cmdb/graph` returns the whole dependency graph, or
with `focus_id` the items around one asset or service (`direction` `up` =
impact, `down` = dependencies, `both`), each with its distance and whether it
is reached through required relations only.
Paperless: `GET /assets/paperless/documents`, `POST
/assets/attachments/{target}/{id}/documents/paperless`, `POST
/assets/documents/{id}/refresh`, `GET /assets/documents/{id}/thumbnail`.
External inventories: `GET /assets/links/sources`, `GET
/assets/links/inventory`, `POST /assets/links/inventory` and
`/assets/links/inventory/record` (up to 100 objects), `GET
/assets/links/inventory/master` (sites, racks and manufacturers with their use) and `POST` (the chosen ones; `dry_run`). `GET /api/v1/integrations/` lists the
integrations and whether they are configured.

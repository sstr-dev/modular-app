# Assets

[Documentation](../README.md) · [User guide](user-guide.md)

Asset management keeps track of devices and infrastructure (computers, monitors,
peripherals, network gear, IoT devices, enclosures, virtual machines) through
their lifecycle, together with locations, people and companies. Open it from
**Assets** in the sidebar.

Services and their dependencies (a small CMDB) are part of it; integrations
(Hetzner, Proxmox) follow later.

## Permissions

| Permission | Allows | Default roles |
| --- | --- | --- |
| `assets:read` | View assets, locations, people, companies, types, models, services and relations | viewer, user, admin |
| `assets:write` | Create and edit assets, locations, people, companies, models, services and relations; change status; add notes | user, admin |
| `assets:manage` | Manage asset types and custom fields; link people to app users (sees app users' names and emails); reveal license keys; delete anything | admin |

The **service catalog** (sidebar *Service catalog*) is open to every signed-in
user, without asset permissions.

Remove `assets:read` from the viewer role if viewers should not see assets (it
includes people's names and contact details). Without a login nothing is
visible.

## Concepts

| Term | Meaning |
| --- | --- |
| Asset type | Kind of asset (e.g. *Monitor*, *Zigbee sensor*) with a category and its own **custom fields** |
| Model | Manufacturer model of one type (e.g. a specific monitor); its default values fill empty custom fields of its assets and take precedence over the field defaults |
| Asset | One device: name, asset tag (unique), serial number, hostname, type and model, manufacturer, location, assigned person, ownership (owned, leased, rented, cloud), purchase data and dates, custom fields, notes |
| Manufacturer | A company chosen on the asset, or else the manufacturer of its model; the asset's own choice wins. Click a company name to list its assets |
| Installed in | An asset can sit inside another one (server in a rack, sensor in an enclosure). Loops are rejected |
| Location | Tree of sites, buildings, rooms, racks, shelves and data centers; a location may be operated by a company (data center, colocation) |
| Person | Someone assets are assigned to, with or without an app login; may belong to a company (external contact). Linking a person to an app user needs `assets:manage`; each user can be linked to one person |
| Company | Manufacturer, supplier and/or service provider with support portal, email, phone and your customer number |

## Asset page

The asset page shows the key facts at the top (image, status, type, location,
assigned person, asset tag, serial number, hostname) and notices such as
*Warranty ends in 10 days*, an upcoming contract notice date, a deleted or
inactive linked printer, or how many items depend on the asset. Below are
tabs: **Overview** (general data and recent activity), **Details** (purchase,
dates, custom fields), **Files** (images, documents), **Dependencies**
(relations, impact, installed assets, linked printer or station, graph),
**Licenses & contracts**, **Maintenance** (recurring tasks, see
[Maintenance](maintenance.md)) and **History**. The tab is part of the address, so
links and the browser's back button keep it; nothing reloads.

- The pencil on *General*, *Purchase & dates* and the custom fields card edits
  just that card in place; **Edit** opens the full form.
- Opened from the asset list, **Previous / Next** (or the keys **K** / **J**)
  step through that list with its filters; **All assets** returns to it.

## Companies, people and locations

Click a name in the list (or **Open** in its menu) for the details:

- **Company:** logo, roles, website, support portal, email and phone (as
  links), customer number, notes, custom fields, contacts (people of the
  company), contracts with it and the assets it made.
- **Person:** contact data, department, company, whether linked to an app
  user, custom fields, assigned assets, licenses and services they are
  responsible for.
- **Location:** path, kind, operator, description, custom fields, locations
  inside it and the assets placed there.

Asset lists show the first 20 entries with a link to the full, filtered asset
list. **Edit** opens the form.

## Lifecycle

| Status | Can change to |
| --- | --- |
| Ordered | In stock, In use, Retired |
| In stock | In use, Repair, Retired |
| In use | In stock, Repair, Retired |
| Repair | In stock, In use, Retired |
| Retired | In stock, Disposed |
| Disposed | — |

Use **Change status** on the asset (optionally with a note). The first change
to *In use* fills *In service since*, retiring fills *Retired on*, unless the
dates are already set. Editing an asset never changes its status.

## History

Every asset has a history: creation, status changes, edits (old and new value
per field), free-text notes and completed [maintenance](maintenance.md) with
time and user. Deleting an asset removes its
history too; prefer the status *Disposed* to keep the record. Deletions of
assets and master data are also written to the audit log.

## Images and documents

Assets and models have **images** and **documents**. An asset also shows the
images and documents of its model (marked *model*); they are managed on the
model (**Types & models → model → Images & documents**), e.g. product photos,
manuals and data sheets.

**Images** (JPEG, PNG, WebP, also from the phone camera): the browser rotates
them upright, downsizes them to at most 2560 px, removes the location and
camera data (EXIF) and creates a thumbnail before uploading. The first image
becomes the primary image; open an image to change its caption, make another
one primary or delete it.

Images (and company logos) can be added in four ways: **choose files**,
**drop** them on the image area (also images dragged from another browser
tab), **paste** a screenshot or copied image with Ctrl+V (anywhere on the
page or dialog, as long as the cursor is not in a text field), or **From
address**: the server loads the image from a public web address (JPEG, PNG,
WebP, GIF, AVIF or BMP, at most `ASSET_IMAGE_FETCH_MAX_BYTES`) and the browser
then processes it like a local file. Addresses in private or local networks
(e.g. `192.168.…`, `10.…`, `localhost`) are refused, also after redirects, so
this cannot be used to read internal services; upload such images as a file.

**Documents** (assets, models, licenses, contracts, consumables) can be an uploaded file (stored on the server, downloaded with
your login), a link to somewhere else, or an existing document attached again:
one invoice for five monitors is stored once and attached to all five. Removing
a document from an asset keeps it for the others; it is deleted when it is
attached nowhere any more. Title, kind (invoice, warranty, manual, license,
contract, other) and date can be edited and apply everywhere. With
[Paperless-ngx](../reference/integrations/paperless.md) configured, a document can also stay in
Paperless and only be referenced.

Files are content-addressed in the [file storage](../reference/settings.md#file-storage):
identical files are stored once and removed when nothing uses them. Deleting an
asset or model also removes its images and the documents attached only to it.
Uploading and removing images and documents needs `assets:write`. Size limits:
see [settings](../reference/settings.md#assets).

## Licenses

**Licenses** (tab *Licenses*) belong to a software **product** (button
*Products*) and have a type (perpetual, subscription, OEM, volume, free), a
number of seats (empty = unlimited), validity, cost and supplier. The license
key is stored encrypted (`DB_ENC_KEY`); lists only show that a key exists.
Users with `assets:manage` can reveal it; every reveal is written to the audit
log (never the key itself). Leaving the key field empty when editing keeps the
stored key.

Open a license to assign seats to assets or people; a full license accepts no
further assignment. Asset pages list their licenses. Documents (e.g. the
license certificate or EULA) can be attached to licenses.

## Consumables

**Consumables** (tab *Consumables*) are articles kept in stock per location,
with an optional minimum. Every stock change is a booking:

| Booking | Effect |
| --- | --- |
| Receipt | Adds stock at a location |
| Issue | Takes stock out, optionally handed to a person or used in an asset |
| Transfer | Moves stock from one location to another |
| Count correction | Sets the counted quantity at a location |

The history shows every booking with user and note. When the total over all
locations falls below the minimum, `assets.consumable_low` is sent once; it is
sent again only after the stock went back up. Locations holding stock cannot be
deleted.

## Contracts

**Contracts** (tab *Contracts*) have a partner company, contacts, status,
term, notice period and optional automatic renewal. Their costs come from the
**lines**, entered like the invoice: name, kind (base price, add-on, IP
addresses, storage, traffic, license, support, setup fee), quantity, net unit
price and billing (once, monthly, quarterly, yearly, by usage), an optional
capacity (e.g. 1000 GB backup space) and the asset, license or service a line
covers.
Lines can be booked and cancelled with their own dates.

- Monthly cost = sum of active lines (quarterly ÷ 3, yearly ÷ 12); one-off
  lines are shown separately, usage-based lines are not summed. Prices are net;
  taxes and discounts are not modelled.
- For automatically renewing contracts the running term is rolled forward from
  the end date; the **notice date** is the end of the running term minus the
  notice period.
- Asset pages list the contracts with a line covering the asset. Invoices and
  contract documents attach to the contract.

Example (rented root server): contract *Dedicated server* with the host as
partner, lines *Server* (1 × 49.00 per month, covers the server asset),
*Additional IPv4* (3 × 1.70 per month), *Storage box* (1 × 45.72 per year,
capacity 1000 GB) and *Setup fee* (once).

## Services and dependencies

**Services** (tab *Services*) are configuration items next to assets:

- **Kind:** business service (*Mail*, *Documentation*), application
  (*Paperless*, *Home Assistant*) or technical service (database, DNS, reverse
  proxy, backup).
- Environment (production, staging, test, development), status (planned,
  active, deprecated, retired), criticality, responsible person, software
  product, version, address and documentation link, custom fields.
- **Deployment** container, Kubernetes, virtual machine, bare metal or SaaS;
  containers also get image and container name. Containers are optional: an
  application can also run directly on an asset.
- The key (derived from the name) is unique per environment.
- Documents attach to services; contract lines can cover a service (e.g. a SaaS
  subscription).

Virtual machines are assets (type category *Virtual machine*) that *run on*
their host.

**Relations** connect assets and services, read as "source *kind* target":

| Kind | Example | Default |
| --- | --- | --- |
| runs on | Redis container runs on the Unraid server | required |
| depends on | NetBox depends on Redis | required |
| is connected to | Sensor is connected to a gateway | required |
| routes through | VM routes through the firewall | required |
| is powered by | Server is powered by the UPS | required |
| is backed up by | Server is backed up by the backup service | optional |
| is part of | NetBox is part of *Documentation* | required |
| is member of | Node is member of the cluster | optional |

For *is part of* and *is member of* the target depends on the source (the
business service on its applications, the cluster on its nodes); for all
others the source depends on the target. A **required** relation means the
dependent item fails when the other one fails; an optional one means it runs
degraded. Relations are added on the asset page or in the service details
(phrased from that item, e.g. "hosts" or "consists of"), or by dragging in the
graph. Duplicates and cycles are refused. Physical installation ("installed
in") stays separate.

**Impact:** asset pages and service details list what fails (or runs degraded)
when the item fails, across any number of steps. **Services → Graph** draws
all services and every asset with a relation, dependents above their
dependencies: each item sits just above what it depends on (a service right
above its host). Lines are coloured by kind (legend in the corner), optional
relations are dashed, and the kind is shown when the pointer is on a line.

- Services that run on an asset are drawn **inside** it (the host), with its
  internal dependencies; the arrow at the host's name hides or shows them,
  and the lines of hidden services then attach to the host. *Services inside
  their host* switches this off.
- **Find** jumps to an item and shows its impact; **Environment** shows only
  services of one environment; **Assets** hides assets; clicking a kind in
  the legend hides those lines.
- Items show their kind by the colour of the left edge (business, application,
  technical service, asset) and their status by a dot.
- Dragged items keep their place per view in this browser; **Reset layout**
  returns to the automatic layout. Click an item to highlight its
impact, drag from the dot below an item onto another to relate them, click a
line to edit it. Asset pages show the same graph around the asset.

**Service catalog:** services marked *Show in the service catalog* appear for
every signed-in user, grouped by catalog category, with description, status
(retired services are hidden), links and the responsible person.

## Printers, stations and agents

The print farm keeps its own records (connection, credentials, live state,
agent configuration, firmware). Asset management links to them instead of
copying them:

- **Printers** and **stations** are recorded as assets (purchase, location,
  warranty, documents, history), **agents** as services (they are software;
  relate them to the computer they *run on*).
- The asset list shows how many printers, stations and agents are not
  recorded yet; **Review** records them one by one. Printer details, the
  stations page and the agents page have a **Record as asset/service** button,
  or **Asset**/**Service** once linked. Recording creates the asset (choose
  type and location) or service, or links an existing one.
- When a printer and the agent running it are both linked, the relation
  *printer depends on agent* is added (optional: a printer keeps printing
  without its agent but cannot be controlled).
- The asset page (**Dependencies → Linked objects**) and the service details
  (**Linked agent**) show the current state read from the source: model,
  firmware or version, IP, print jobs and hours printed, last contact. These
  details need read access to the source (`printers:read` for printers;
  stations and agents are superuser-only); others see only the name.
- Nothing is written back to the printer, station or agent. If one is deleted,
  the link stays marked *deleted* with its last state and the asset's history
  notes it; unlink it when no longer needed.

## Integrations

Paperless-ngx, NetBox and Wazuh are described in the [integration reference](../reference/integrations/README.md).

## Reminders

Once per hour the backend checks license expiry, contract notice dates,
contract ends (not for auto-renewing contracts) and warranty ends (not for
retired or disposed assets) within `ASSET_REMINDER_DAYS` (default 30) and sends
each reminder once per date through the [notification](notifications.md)
channels. Changing the date sends it again for the new date. Enable the
events under **Settings → Notifications**.

## Logos and thumbnails

Companies can have a logo (**Companies → Edit → Upload logo**); the browser
reduces it to 256 px. The asset list shows a small thumbnail: the asset's
primary image, else the primary image of its model.

## Export, import and API

File formats and the API are described in [Asset import, export and API](../reference/assets-import-export.md).

## Graph

**Locations → Graph** shows locations as nested boxes (site → building → room
→ rack) with the assets placed in them and the assets installed in other
assets; a dot shows each asset's status. The arrow next to a box's name hides
or shows its content; boxes with more than 20 items start collapsed. Click a
location to list its assets, an asset to open it. Assets without location are
not shown; at most 5000 assets are drawn.

All graphs (locations, services, asset page, agent topology) have a **Find**
box in the top-left corner: it jumps to an item without changing the zoom
(opening a collapsed box if needed); **Show all** fits the whole graph.
Dragged items keep their place per view: in this browser, or for all devices
and users when *Store graph layouts on the server* is on (settings → Graphs;
saving then needs the right to edit that graph, e.g. `assets:write`).
**Reset layout** returns to the automatic layout. **Export PNG / SVG** (top
right) downloads the whole graph as an image in the current theme, or copies
it to the clipboard (PNG as an image to paste into chats or documents, SVG as
markup). Copying needs HTTPS or `localhost`; otherwise only download is
offered.

## Custom fields

Licenses, contracts, consumables and services show their custom fields in the
detail panel (grouped by section); companies, people and locations show them
in the edit dialog.

Asset types define the custom fields of their assets (**Assets → Types &
models**). Companies, people and locations share one set of custom fields each
(**Assets → Custom fields**, needs `assets:manage`); so do licenses,
consumables, contracts and services.

| Field type | Value |
| --- | --- |
| Text | Up to 2000 characters |
| Number | Any number, optional unit (e.g. W, GB) |
| Yes/No | Checkbox |
| Date | Calendar date |
| Choice / Multiple choice | One or several of the listed options |
| Link (URL) | `http(s)` address, shown as a link |

A field can have a **section** (e.g. *Hardware*, *Network*): forms and
detail pages show the fields under one heading per section, fields without a
section first, then the sections in the order they first appear. Sections are
free text; the editor suggests the ones already used. In YAML the key is
`group` (`- {key: cpu, label: CPU, group: Hardware}`); exports order the custom
field columns the same way.

A field can have a **default value**. Empty fields are filled when a record is
saved: for assets first from the selected model's defaults, then from the
field's default. The forms show these values in advance; switching type or
model replaces prefilled values but keeps anything you typed. Because the
default fills every empty value, a field with a default cannot stay empty;
existing records get it the next time they are saved. A default must be a
valid value of the field (e.g. one of the options).

The **key** stores the value; it is derived from the label for new fields.
Renaming a key or removing a field leaves old values stored until the asset is
saved next, when they are dropped. A new required field must be filled the next
time an existing asset is saved.

## Deleting master data

Locations, companies, people, types and models that are still in use cannot be
deleted: empty the location, reassign the assets, or set companies and people
inactive instead.


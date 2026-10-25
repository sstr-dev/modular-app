# Dashboard and navigation

## Find your pages

| Page | What you can do |
| --- | --- |
| `/` | View API status, active workers, recent tasks and application shortcuts. |
| `/tasks/examples` | Run example tasks. |
| `/tasks/workers` | View worker details. |
| `/tasks/history` | Browse task history. |
| `/settings/menu` | Edit navigation and manage applications, installations, updates, ZIP uploads and rollback. |
| `/webapps` | Open the application workspace (**Apps → Manager**). |

The dashboard refreshes every 30 seconds while visible. Applications appear under
**Apps → Category → Entry**. Embedded pages keep the same navigation; **↗** opens
an embedded page in a new tab. See [Web apps](webapps.md) for details.

The menu button cycles through **Off → On → Icons only**. The theme button cycles
through **Auto → Day → Night**; Auto follows your system theme. These choices are
saved in your browser.

## Sort the menu

Open `/settings/menu` and use **Menu order**:

1. Choose **Manual** to move groups, subgroups and pages with the arrow buttons.
   Choose **By name** for alphabetical sorting at every level.
2. Click **Save order**.

The saved order applies immediately to all users, including embedded pages.
Switching to alphabetical sorting keeps your saved manual order for later use.

Configuration in `.env` supplies the defaults until an order is saved in the editor:

| Setting | Purpose |
| --- | --- |
| `MENU_SORT` | `manual` (default) or `name` (alphabetical, ignoring case). |
| `MENU_ORDER` | JSON object assigning manual priorities to page paths or full group names. Lower numbers come first. |

For `MENU_ORDER`, separate nested group names with ` / `. Use `/links/<id>` for
embedded custom pages and the destination URL for external links. Listed nodes come
before unlisted nodes. Unlisted nodes keep their existing order: module order for
built-in pages and **Position** values for custom links.

**Saved editor preferences override these defaults.** Changes to `.env` require an
app restart.

## Set the brand name and logo

Branding is configured only in `.env`:

| Setting | Purpose |
| --- | --- |
| `BRAND_NAME` | Name shown in the navigation and browser title. |
| `BRAND_LOGO_TYPE` | Logo source type from the table below. |
| `BRAND_LOGO` | Value for that source type. |

| Logo type | What to put in `BRAND_LOGO` |
| --- | --- |
| `file` | Local image file path, absolute or relative to the app's working directory. |
| `image` | Local absolute image URL, HTTPS URL or image data URL. |
| `data` | Complete image data URL, using base64 or percent encoding. |
| `svg` | Local absolute URL, HTTPS URL or SVG markup. |
| `icon` | Heroicons name. Optionally prefix it with `24-outline:`, `24-solid:`, `20-solid:` or `16-solid:`. |
| `class` | Space-separated CSS classes. The matching icon stylesheet must already be loaded. |
| `unicode` | A character or emoji. |

Local files are embedded automatically; no additional static route is needed.
Supported formats are PNG, JPEG, GIF, WebP, AVIF, SVG, ICO and BMP. Files and decoded
data URLs are limited to **1 MiB**. SVG markup is displayed as an image.

Restart the app after changing branding. The name and logo appear on both regular
and embedded pages. See [.env.example](../../../.env.example) for the default settings.

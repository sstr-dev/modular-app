# Modular App frontend

[Handbook](../docs/README.md) · [Backend reference](../backend/README.md)

React, TypeScript, Vite, TanStack Router/Query, Tailwind CSS and shadcn/ui.
Use Bun for installation and scripts. Backend setup is documented in
[backend/README.md](../backend/README.md).

## Development

From the repository root:

```bash
bun install --frozen-lockfile
```

The Vite dev server proxies `/api` (including WebSockets) to `VITE_API_URL`, or
to `http://127.0.0.1:8000` when it is empty. With `VITE_API_URL` empty the
browser only talks to Vite, so no CORS setting is needed; this is also the setup
for OIDC login in development (App settings → Public URL = the Vite URL).

With `VITE_API_URL=http://localhost:8000` in `frontend/.env` the browser calls the
API directly; then include `http://localhost:5173` in the backend's
comma-separated `CORS_ORIGINS`. Use an origin without `/api/v1`; generated methods
include that prefix. The backend reads the root `.env`, not `frontend/.env`.

Prepare the database following the backend README and start the API from `backend/`
with `uv run --locked uvicorn app.main:app --reload`. Then, from the repository root:

```bash
bun run --filter frontend dev
```

Open <http://localhost:5173/>. Vite updates the development UI without a production
build. This setup does not require PostgreSQL specifically; SQLite is also supported.

## Build and serve with FastAPI

From the repository root:

```bash
bun run --filter frontend build
```

The build type-checks the frontend and writes assets to `backend/app/frontend/`,
replacing the previous generated output. Set `SERVE_FRONTEND=true` in the backend
configuration and open <http://localhost:8000/>. Leave `VITE_API_URL` unset or empty
when using the same origin. Vite variables are embedded at build time: rebuild
when changing them or frontend source. Restarting FastAPI alone serves the old build.

For API-only operation, set `SERVE_FRONTEND=false`; deleting frontend files or
changing application code is unnecessary.

## API client and generated files

From the repository root:

```bash
bash scripts/generate-client.sh
```

The script exports OpenAPI by importing `app.main` with `FASTAPI_ENV=development`
(through `uv run` in `backend/`), generates the TypeScript client and runs
`bun run lint`, which applies Biome's unsafe fixes to the whole frontend.
Backend dependencies and valid configuration must be available. No running API or
database migration is needed. Review generated and formatting changes before committing.

Alternatively, with a development/test API running, save `/api/v1/openapi.json` as
`frontend/openapi.json`, then run from `frontend/`:

```bash
bun run generate-client
```

Configuration is in `openapi-ts.config.ts`. Services are grouped by OpenAPI tags.
Only schema-visible operations are generated; installed-app file-serving routes
are intentionally excluded. Regenerate after API/schema changes, then rebuild if
using the FastAPI-served frontend.

Do not manually edit `src/client/`, `src/routeTree.gen.ts` or `backend/app/frontend/`.
The client generator, TanStack Router plugin and Vite build overwrite those files.

## Structure and features

- `src/routes/`: file routes (TanStack Router): dashboard, printer pages (fleet,
  printers, print files, projects, schedule, print history), administration,
  apps, notes and settings.
- `src/components/`: one folder per feature (`Printers/` with `Details/`,
  `Filament/`, `Nfc/`, `Inventory/`, `Costs/`, `Camera/`; `Production/`,
  `Devices/`, `Agents/`, …), shared building blocks in `Common/`, shadcn
  primitives in `ui/`.
- `src/components/Settings/ModuleSettings.tsx`: generic form for every settings
  section the backend registers (App settings tabs).
- `src/hooks/`: `useAuth` (current user, `can("module:action")`), `useAppsMenu`,
  `useAppSettings`, `usePrinterOverview`/`usePrinterEnergy`, `useWorkerEvents`,
  `useUnsavedChanges`, `useCustomToast`, …
- `src/client/`: generated API types, SDK, TanStack Query options and HTTP client.
- `src/lib/`: shared utilities: `queryKeys` (`invalidate`/`allOf`), `rpc` (live
  JSON-RPC connection with reconnect), `session`, `pagination`, `utils`
  (`formatBytes`, …).
- `public/assets/images/`: logos and favicon.

The dashboard displays launchable apps, recent private/shared notes and printer
energy. Menu and
page access depend on permissions returned by `/users/me`; backend authorization
remains authoritative. Private notes are never exposed to other users. Shared
notes can be edited with write permission, but only their creator can change
visibility or delete them.

Breadcrumbs follow routes and selected apps. `data-page-title` and
`data-page-description` hide duplicate headings when header breadcrumbs are shown.
Page actions include opening windows and reloading the current app. Protected app
sessions renew without frame reload; public apps use a stable direct URL without
session renewal. Worker live updates use an authenticated API event stream.

Set the app name under **App settings** for page titles and the footer. The frontend loads it from `/api/v1/app-settings/public-info`; changes do not require a rebuild. Logo assets are selected by
`src/components/Common/Logo.tsx`; the favicon is declared in `index.html`.

## Validation

From `frontend/`:

```bash
bunx tsc -p tsconfig.build.json --noEmit
bunx biome check src tests      # check only, changes nothing
bun test tests-unit             # unit tests (bun:test), no backend needed
```

`bun run lint` applies fixes, including unsafe Biome fixes, which once removed a
deliberate hook dependency; review the diff after it.

## Playwright

End-to-end tests live in `tests/` and need installed browsers
(`bunx playwright install`) and a running backend. Configure the backend, database
and test credentials (the bootstrap `FIRST_SUPERUSER*` values) before running
them; inspect `playwright.config.ts` and `tests/config.ts` for requirements.
Run them against an isolated instance with a copied database, never the
development database: tests change settings and data.

From `frontend/`:

```bash
bun run test
bun run test:ui
```

By default Playwright starts or reuses the Vite server at `http://localhost:5173`.
Set `PLAYWRIGHT_BASE_URL` to target an already running frontend; in that mode
Playwright does not start the server.

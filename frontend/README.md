# Modular App frontend

React, TypeScript, Vite, TanStack Router/Query, Tailwind CSS and shadcn/ui.
Use Bun for installation and scripts. Backend setup is documented in
[backend/README.md](../backend/README.md).

## Development

From the repository root:

```bash
bun install --frozen-lockfile
```

For the separate Vite server, set `VITE_API_URL=http://localhost:8000` in
`frontend/.env`. Use an origin without `/api/v1`; generated methods include that
prefix. The backend reads the root `.env`, not `frontend/.env`. Include
`http://localhost:5173` in its comma-separated `CORS_ORIGINS` setting.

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
uv run bash scripts/generate-client.sh
```

The script exports OpenAPI by importing `app.main` with `FASTAPI_ENV=development`,
generates the TypeScript client and runs the frontend linter with automatic fixes.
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

- `src/routes/`: dashboard, apps, notes, settings, administration and worker pages.
- `src/components/`: shared UI, sidebar and navigation.
- `src/hooks/useAuth.ts`: current user and effective permission checks.
- `src/hooks/useAppsMenu.ts`: permission-filtered app catalog shared by menu and dashboard.
- `src/client/`: generated API types, SDK and HTTP client.
- `src/lib/`: shared frontend utilities.
- `public/assets/images/`: logos and favicon.

The dashboard displays launchable apps and recent private/shared notes. Menu and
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
bun run lint
```

`lint` applies fixes, including unsafe Biome fixes; review the diff. To check without
modifying files, use `bunx biome check src`.

## Playwright

Existing tests live in `tests/`. Configure the backend, database and test credentials
before running them; inspect `playwright.config.ts` and test setup for requirements.
The supplied root Compose file does not define a `backend` service.

From `frontend/`:

```bash
bun run test
bun run test:ui
```

By default Playwright starts or reuses the Vite server at `http://localhost:5173`.
Set `PLAYWRIGHT_BASE_URL` to target an already running frontend; in that mode
Playwright does not start the server. Tests can modify application data, so use a
separate test database. These commands are documented here, not run during README
maintenance.

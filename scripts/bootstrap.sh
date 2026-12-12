#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
  printf '%s\n' 'Usage: scripts/bootstrap.sh' 'Install locked backend/frontend dependencies, migrate, initialize the administrator and build the frontend.' 'Requires a configured root .env and reachable database. Does not start services.'
  exit 0
fi
[[ "$#" -eq 0 ]] || { printf '%s\n' 'Unknown arguments; use --help.' >&2; exit 2; }
if [[ ! -f "$ROOT/.env" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  printf '%s\n' 'Created .env. Configure it using docs/reference/settings.md, then rerun bootstrap.' >&2
  exit 1
fi
command -v uv >/dev/null 2>&1 || { printf '%s\n' 'uv is required.' >&2; exit 1; }
command -v bun >/dev/null 2>&1 || { printf '%s\n' 'bun is required.' >&2; exit 1; }
cd "$ROOT/backend"
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.initial_data
cd "$ROOT"
bun install --frozen-lockfile
bun run --filter frontend build
printf '%s\n' 'Bootstrap complete. Select services with scripts/start.sh; see docs/operations/operations.md.'

#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
command -v uv >/dev/null 2>&1 || { printf '%s\n' 'uv is required: https://docs.astral.sh/uv/getting-started/installation/' >&2; exit 1; }
if [[ -n "${PYTHON:-}" ]]; then export UV_PYTHON="$PYTHON"; fi
uv sync --locked
if [[ ! -f .env ]]; then cp .env.example .env; fi
mkdir -p data
if [[ ! -f src/app/frontend/static/css/app.css ]]; then uv run --locked python scripts/frontend.py; fi
uv run --locked alembic upgrade head
printf '%s\n' 'Bootstrap complete.' './scripts/start.sh'

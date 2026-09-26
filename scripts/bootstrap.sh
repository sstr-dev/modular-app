#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
"${PYTHON:-python3}" -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
if [[ ! -f .env ]]; then cp .env.example .env; fi
mkdir -p data
.venv/bin/python scripts/frontend.py
.venv/bin/alembic upgrade head
printf '%s\n' 'Bootstrap complete.' 'source .venv/bin/activate' './scripts/start.sh'

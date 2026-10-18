#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
if [[ "$#" -eq 0 ]]; then set -- upgrade head; fi
exec uv run --locked alembic "$@"

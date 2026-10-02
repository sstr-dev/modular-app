#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

sync=false
options=()
for argument in "$@"; do
  case "$argument" in
    --sync) sync=true ;;
    *) options+=("$argument") ;;
  esac
done

if "$sync"; then
  if [[ ${#options[@]} -ne 0 ]]; then
    printf '%s\n' 'Use --sync on its own; display filters apply only to update checks.' >&2
    exit 2
  fi
  # Resolve newer compatible versions before installing the updated lock.
  uv lock --upgrade
  exec uv sync --locked
fi

# Inspect available versions without changing the lockfile or environment.
exec uv tree --locked --outdated --no-cache "${options[@]}"

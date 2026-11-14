#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
usage() {
  cat <<'HELP'
Usage:
  scripts/build.sh [frontend] [--dry-run]
  scripts/build.sh --compose-file FILE [--profile NAME ...] [SERVICE ... | all] [--no-cache] [--pull] [--dry-run]

Without --compose-file, build the current frontend using Bun/Vite.
With --compose-file, build services declared by that Compose file. Omitting services
or selecting all lets Compose build all configured buildable services.
--profile enables services in a Compose profile (e.g. agent in compose.app.yml).
Builds never start/replace containers or run migrations.
HELP
}
fail() { printf '%s\n' "$1" 'Use --help for usage.' >&2; exit 2; }
compose_file=""
services=()
options=()
profiles=()
dry_run=false
while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --compose-file)
      [[ "$#" -ge 2 && -n "$2" ]] || fail '--compose-file requires a path.'
      compose_file="$2"; shift 2 ;;
    --profile)
      [[ "$#" -ge 2 && "$2" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || fail '--profile requires a profile name.'
      profiles+=(--profile "$2"); shift 2 ;;
    --no-cache|--pull) options+=("$1"); shift ;;
    --dry-run) dry_run=true; shift ;;
    --help|-h) usage; exit 0 ;;
    -*) fail "Unknown option: $1" ;;
    *) [[ "$1" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || fail 'Invalid service name.'
       services+=("$1"); shift ;;
  esac
done
if [[ -z "$compose_file" ]]; then
  [[ ${#options[@]} -eq 0 && ${#profiles[@]} -eq 0 ]] || fail 'Container options require --compose-file.'
  [[ ${#services[@]} -eq 0 || ( ${#services[@]} -eq 1 && "${services[0]}" == frontend ) ]] || fail 'Only frontend is available locally; container targets require --compose-file.'
  build_command=(bun run --filter frontend build)
else
  [[ -f "$compose_file" ]] || fail "Compose file not found: $compose_file"
  for service in "${services[@]}"; do
    if [[ "$service" == all ]]; then
      [[ ${#services[@]} -eq 1 ]] || fail 'Use all by itself.'
      services=(); break
    fi
  done
  build_command=(bash "$ROOT/scripts/compose.sh" "${profiles[@]}" -f "$compose_file" build "${options[@]}" "${services[@]}")
fi
if "$dry_run"; then
  printf '%q ' "${build_command[@]}"
  printf '\n'
  exit 0
fi
exec "${build_command[@]}"

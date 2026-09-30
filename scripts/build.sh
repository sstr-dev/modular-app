#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

usage() {
  cat <<'HELP'
Usage: ./scripts/build.sh [TARGET ...] [OPTIONS]

Targets:
  all             All application containers (default)
  api             API container
  frontend        Nginx container with compiled CSS and static assets
  worker          Background worker container
  worker-routing  Optional routing worker container
  flask           Flask container
  migrate         Database migration container
  agent           Example agent container
  css             Local frontend CSS only (no containers)

Options:
  --no-cache      Rebuild container layers without cache
  --pull          Check for newer container base images
  --watch         Watch local frontend sources (css only)
  --dry-run       Show the build command without running it
  -h, --help      Show this help

Examples:
  ./scripts/build.sh
  ./scripts/build.sh api worker
  ./scripts/build.sh frontend --no-cache
  ./scripts/build.sh css --watch

Uses COMPOSE_COMMAND from your environment or .env (Docker or Podman).
Builds do not start services, run migrations or replace running containers.
HELP
}

fail() { printf '%s\n' "$1" 'Use --help for available targets and options.' >&2; exit 2; }

targets=()
build_options=()
watch=false
dry_run=false
for argument in "$@"; do
  case "$argument" in
    all|api|frontend|worker|worker-routing|flask|migrate|agent|css) targets+=("$argument") ;;
    --no-cache|--pull) build_options+=("$argument") ;;
    --watch) watch=true ;;
    --dry-run) dry_run=true ;;
    -h|--help) usage; exit 0 ;;
    *) fail "Unknown target or option: $argument" ;;
  esac
done

if [[ ${#targets[@]} -eq 0 ]]; then targets=(all); fi
for target in "${targets[@]}"; do
  if [[ "$target" == all || "$target" == css ]]; then
    [[ ${#targets[@]} -eq 1 ]] || fail "Use '$target' on its own, without other targets."
  fi
done

if [[ "${targets[0]}" == css ]]; then
  [[ ${#build_options[@]} -eq 0 ]] || fail '--no-cache and --pull apply only to container builds.'
  command=(.venv/bin/python scripts/frontend.py)
  if "$watch"; then command+=(--watch); fi
else
  if "$watch"; then fail '--watch requires the css target.'; fi
  if [[ "${targets[0]}" == all ]]; then
    targets=(api frontend worker worker-routing flask migrate agent)
  fi
  command=(./scripts/compose.sh -f compose.app.yml build "${build_options[@]}" "${targets[@]}")
fi

if "$dry_run"; then
  printf '%q ' "${command[@]}"
  printf '\n'
  exit 0
fi
[[ -x .venv/bin/python ]] || fail 'Project environment missing. Run ./scripts/bootstrap.sh first.'
exec "${command[@]}"

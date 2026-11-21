#!/usr/bin/env bash
# Container entrypoint of the application image: the first argument picks the
# role, anything else runs as given (e.g. `python -m app.core.storage.migrate`).
#
#   api       HTTP API and built frontend (default; exactly one per deployment)
#   worker    Celery worker
#   beat      Celery Beat scheduler (exactly one per deployment)
#   migrate   Alembic migrations and initial data, then exit
#
# `exec` replaces this shell, so stop signals reach the process directly.
set -euo pipefail

role="${1:-api}"
[[ "$#" -gt 0 ]] && shift

case "$role" in
  api)
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers "$@"
    ;;
  worker)
    exec python -m app.workers.main "$@"
    ;;
  beat)
    exec python -m app.workers.beat "$@"
    ;;
  migrate)
    exec bash scripts/prestart.sh "$@"
    ;;
  *)
    exec "$role" "$@"
    ;;
esac

# syntax=docker/dockerfile:1
# Build from the repository root (uv and bun workspaces live there):
#   docker build -f backend/Dockerfile --target api .
# api, worker, beat and migrate share every layer (one venv, stored once per
# host); agent gets its own small venv (dependency group "agent"), agent-nfc
# adds the PC/SC library for NFC readers.

FROM docker.io/oven/bun:1 AS frontend-build
WORKDIR /app
COPY package.json bun.lock /app/
COPY frontend/package.json /app/frontend/
WORKDIR /app/frontend
RUN bun install --frozen-lockfile
COPY ./frontend /app/frontend
ARG VITE_API_URL=
# Vite writes to ../backend/app/frontend (served by the API).
RUN bun run build


FROM docker.io/library/python:3.14-slim AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /bin/uv
# Ref: https://docs.astral.sh/uv/guides/integration/docker/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
# Dependencies only (cached until the lock file changes); the workspace member's
# pyproject is needed to resolve the `app` package.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=backend/pyproject.toml,target=backend/pyproject.toml \
    uv sync --locked --no-dev --no-install-workspace --package app
COPY pyproject.toml uv.lock /app/
COPY backend/pyproject.toml backend/README.md backend/alembic.ini /app/backend/
COPY backend/app /app/backend/app
# Editable install: the venv points at /app/backend, the same path at runtime.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package app


FROM docker.io/library/python:3.14-slim AS agent-build
COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
# Only the agent group: no FastAPI, Celery, Postgres, boto3, ...
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=backend/pyproject.toml,target=backend/pyproject.toml \
    uv sync --locked --package app --only-group agent


FROM docker.io/library/python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
RUN useradd --create-home --uid 10001 app
WORKDIR /app/backend


# Usually runs next to the printers; credentials, cache and transfers live in
# /app/backend/.agent (mount a volume). Enroll with AGENT_ENROLLMENT_FILE or
# AGENT_BACKEND_URL, AGENT_ID and AGENT_ENROLLMENT_TOKEN.
FROM base AS agent
RUN mkdir .agent && chown app:app .agent
COPY --from=agent-build /app/.venv /app/.venv
COPY backend/agent ./agent
USER app
VOLUME ["/app/backend/.agent"]
CMD ["python", "-m", "agent.main"]


# Agent with NFC reader support (module `nfc`): adds the PC/SC client library.
# The reader stays on the host's pcscd; mount its socket:
#   -v /run/pcscd:/run/pcscd
FROM agent AS agent-nfc
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpcsclite1 \
    && rm -rf /var/lib/apt/lists/*
USER app


FROM base AS runtime
# One volume for all state (the relative defaults differ between settings).
ENV STORAGE_DIR=/app/data/storage \
    PRINT_FILES_DIR=/app/data/print-files \
    PLUGINS_DIR=/app/data/plugins \
    WEBAPPS_ROOT=/app/data/webapps
# backend/data links to the volume: Celery beat keeps its schedule there.
RUN mkdir -p /app/data && ln -s /app/data /app/backend/data \
    && chown app:app /app/data
COPY --from=python-build /app/.venv /app/.venv
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/scripts ./scripts
COPY backend/app ./app
COPY --from=frontend-build /app/backend/app/frontend ./app/frontend
USER app
VOLUME ["/app/data"]

FROM runtime AS worker
CMD ["python", "-m", "app.workers.main"]

# Exactly one per deployment.
FROM runtime AS beat
CMD ["python", "-m", "app.workers.beat"]

# Migrations and initial data; run before api/worker start.
FROM runtime AS migrate
CMD ["bash", "scripts/prestart.sh"]

# Last stage = default target. One process: the lifespan runs background loops
# (auto power-off, offline watch, production runner) and holds agent sockets,
# so scale with more containers only after those are made multi-process safe.
FROM runtime AS api
# The built frontend is part of the image.
ENV SERVE_FRONTEND=true
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/utils/health-check/', timeout=3)"]
CMD ["fastapi", "run", "app/main.py", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

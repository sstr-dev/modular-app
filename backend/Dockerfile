# syntax=docker/dockerfile:1
# Build from the repository root (uv and bun workspaces live there):
#   docker build -f backend/Dockerfile --target app .
# Targets (images): app (api/worker/beat/migrate, role = command argument),
# app-ffmpeg (app + ffmpeg), agent (own small venv, dependency group "agent"),
# agent-nfc (agent + PC/SC library). Build arguments APP_VERSION and
# APP_REVISION set the version shown in the app and the OCI labels.

FROM --platform=$BUILDPLATFORM docker.io/oven/bun:1 AS frontend-build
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
# MIT license notice in every image.
COPY LICENSE /app/LICENSE
WORKDIR /app/backend


# Usually runs next to the printers; credentials, cache and transfers live in
# /app/backend/.agent (mount a volume). Enroll with AGENT_ENROLLMENT_FILE or
# AGENT_BACKEND_URL, AGENT_ID and AGENT_ENROLLMENT_TOKEN.
FROM base AS agent
RUN mkdir .agent && chown app:app .agent
COPY --from=agent-build /app/.venv /app/.venv
COPY backend/agent ./agent
ARG APP_VERSION=dev
ARG APP_REVISION=
ENV APP_VERSION=$APP_VERSION \
    APP_REVISION=$APP_REVISION
LABEL org.opencontainers.image.title="modular-app-agent" \
      org.opencontainers.image.description="LAN agent for printers and NFC readers" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version=$APP_VERSION \
      org.opencontainers.image.revision=$APP_REVISION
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
    TIMELAPSE_DIR=/app/data/timelapse \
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

# Application image: one image for every role, chosen by the entrypoint
# argument (api, worker, beat, migrate; see scripts/entrypoint.sh), so all
# roles of a deployment always run the same version. Run exactly one api (its
# lifespan runs the background loops and holds agent and device connections)
# and exactly one beat.
FROM runtime AS app
ARG APP_VERSION=dev
ARG APP_REVISION=
ENV APP_VERSION=$APP_VERSION \
    APP_REVISION=$APP_REVISION \
    SERVE_FRONTEND=true
LABEL org.opencontainers.image.title="modular-app" \
      org.opencontainers.image.description="A modular, self-hosted platform that brings tools, integrations, and event-driven automation together." \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version=$APP_VERSION \
      org.opencontainers.image.revision=$APP_REVISION
EXPOSE 8000
# Only the api role answers HTTP; other roles report healthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; b'uvicorn' in open('/proc/1/cmdline', 'rb').read() and urllib.request.urlopen('http://127.0.0.1:%s/api/v1/utils/health-check/' % os.environ.get('PORT', '8000'), timeout=3)"]
ENTRYPOINT ["/app/backend/scripts/entrypoint.sh"]
CMD ["api"]

# Same image plus ffmpeg for MP4 camera timelapses (docs/guide/cameras.md); about
# 450 MB larger. Only the api role renders timelapses, so run just the api from
# this variant (tag suffix -ffmpeg); without ffmpeg they are stored as MJPEG.
FROM app AS app-ffmpeg
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
USER app

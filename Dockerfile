# syntax=docker/dockerfile:1
FROM docker.io/library/python:3.14-slim AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.12.22 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=0 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml README.md uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM docker.io/library/python:3.14-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=python-build /app/.venv /app/.venv
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data && chown app:app /app/data
COPY alembic.ini ./
COPY migrations ./migrations
USER app

FROM runtime AS api
ENV API_HOST=0.0.0.0 SERVE_FRONTEND=true MOUNT_FLASK=false
EXPOSE 8000
CMD ["python", "-m", "app.api.fastapi.main"]

FROM runtime AS worker
CMD ["python", "-m", "app.workers.main"]

FROM runtime AS flask
ENV FLASK_HOST=0.0.0.0
EXPOSE 8001
CMD ["python", "-m", "app.flask_app.main"]

FROM runtime AS migrate
CMD ["python", "-m", "alembic", "upgrade", "head"]

FROM runtime AS agent
CMD ["python", "-m", "app.agents.example"]

FROM docker.io/library/python:3.14-slim AS frontend-build
WORKDIR /build
COPY scripts/frontend.py scripts/tailwind-lock.json ./scripts/
COPY src/app/frontend ./src/app/frontend
RUN python scripts/frontend.py

FROM docker.io/nginxinc/nginx-unprivileged:1.28-alpine AS frontend
ENV API_UPSTREAM=api:8000 FLASK_UPSTREAM=flask:8001
COPY deploy/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=frontend-build /build/src/app/frontend/static /usr/share/nginx/html/static
EXPOSE 8080

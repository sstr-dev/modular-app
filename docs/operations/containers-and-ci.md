# Containers and CI

[Documentation](../README.md) · [Installation and operations](operations.md) · [Settings](../reference/settings.md)

Container images, Compose profiles, CI and the package registry.

## Containers

Images are built from `backend/Dockerfile` (build context: repository root).
Always pass a target; `compose.app.yml` does that for you.

| Image (target) | Tag suffix | Platforms | Contents |
| --- | --- | --- | --- |
| `modular-app` (`app`) | – | amd64 | API with built frontend, worker, beat, migrate |
| `modular-app` (`app-ffmpeg`) | `-ffmpeg` | amd64 | `app` plus ffmpeg for MP4 timelapses (about 450 MB more) |
| `modular-app-agent` (`agent`) | – | amd64 | LAN agent, own small venv (dependency group `agent`) |
| `modular-app-agent` (`agent-nfc`) | `-nfc` | amd64 | `agent` plus the PC/SC library for NFC readers (module `nfc`) |

The application image runs one role per container, chosen by the command
argument of its entrypoint (`backend/scripts/entrypoint.sh`); every other
command runs as given, e.g. `python -m app.core.storage.migrate`:

| Command | Process | Notes |
| --- | --- | --- |
| `api` (default) | `uvicorn app.main:app` | Serves the built frontend; exactly one per deployment (background loops, agent and device connections); `PORT` (default 8000) |
| `worker` | `app.workers.main` | Scale by adding containers with unique `WORKER_NAME`s |
| `beat` | `app.workers.beat` | Exactly one |
| `migrate` | `scripts/prestart.sh` | Migrations and initial data, then exits; run before api/worker/beat |

All roles of a deployment use the same image tag, so API, worker and schema
always match. The image health check only probes the `api` role; other roles
report healthy. (Podman ignores `HEALTHCHECK` when it builds OCI images; Docker
and Buildx keep it.) The running version (`APP_VERSION`, `APP_REVISION`, set as
build arguments) appears in the footer and at `GET /api/v1/utils/version`
(signed in); outside images it is `dev`.

### Compose

`compose.app.yml` runs valkey, migrate, api, worker and beat (agents with the
profiles `agent`/`agent-nfc`). Image names come from `APP_IMAGE`, `AGENT_IMAGE`
and `APP_TAG` in `.env` (default `modular-app:local`):

- **From the registry:** set `APP_IMAGE`, `AGENT_IMAGE` and `APP_TAG` (e.g.
  `1.2.3`), then `docker compose -f compose.app.yml pull` and `up -d`.
- **Built locally:** `bash scripts/build.sh --compose-file compose.app.yml all`
  (`--profile agent agent` for the agent; `--no-cache`, `--pull`, `--dry-run`).
  `APP_VERSION`/`APP_REVISION` in `.env` set the shown version.

All state lives in the `/app/data` volume. Compose overrides the Valkey URLs and
data paths from `.env`; set `CONTAINER_DATABASE_URL` for PostgreSQL (the
PostgreSQL service of `docker-compose.yml` belongs to another Compose project;
use the host address) and `API_PORT` for another published port. `.env` must
contain `SECRET_KEY` and the bootstrap administrator, because `migrate` runs
`app.initial_data`; a `FIRST_SUPERUSER_PASSWORD_FILE` must be a path inside the
container. Behind a reverse proxy set `FORWARDED_ALLOW_IPS`.

Camera timelapses are stored as MJPEG unless ffmpeg is available. For MP4, set
`API_IMAGE_VARIANT=-ffmpeg`: only the api then runs from the `-ffmpeg` image,
because only the API process renders timelapses; worker, beat and migrate keep
the smaller image. The optional event monitor is not containerized. Container
lifecycle remains under Compose wrappers, separate from local PID management.

### CI and registry

Forgejo Actions (Forgejo 17, runner 13 with the Kubernetes plugin) runs the build
workflow below; `docs.yml` checks the doc links. The station firmware has its own
workflow in the repository `modular-app-station`: native tests, builds for esp32s3 and esp32, and on
`main` the generic package `station-firmware`
([Devices](../guide/devices.md#firmware-updates)).


| Workflow | Trigger | Work |
| --- | --- | --- |
| `.forgejo/workflows/build.yml` | Pushes and pull requests that change build-relevant files (see below) | ruff (lint, format check), pytest with a Valkey service, Biome, `tsc`, frontend unit tests; mypy is not a gate yet (legacy errors) |
| | Push to `main`, tags `v*`, manual | After the checks: the four images above, built with Buildx and pushed to the instance's container registry as `<host>/<owner>/modular-app` and `…/modular-app-agent`; amd64 only (the runner nodes have no QEMU/binfmt_misc for arm64) |
| | Tags `v*` | The agent package `modular-app-agent` (wheel and sdist) to the PyPI registry ([Agents](../guide/agents.md#python-package)) |

The build workflow runs only when a push or pull request changes
`backend/`, `frontend/`, `package.json`, `bun.lock`, `pyproject.toml`,
`uv.lock`, `.python-version`, `LICENSE`, `.dockerignore`, or the workflow and
its helpers in `.forgejo/`; Markdown files do not count, except
`backend/README.md` (part of the Python package). Changes only to `docs/`, the
root README or other files skip it. Tags `v*` and
manual runs (`workflow_dispatch`) build regardless.

The build workflow uses `UV_LINK_MODE=copy` for container cache compatibility and
reports the 20 slowest pytest phases. Tests copy an empty SQLite schema built
once per session into a separate database per test. Explicit `TEST_DATABASE_URL`
runs retain schema creation and cleanup for each test.

| Git ref | Image tags |
| --- | --- |
| Tag `v1.2.3` | `1.2.3`, `1.2`, `latest`, `sha-<commit>` (each with the variant suffix, e.g. `1.2.3-ffmpeg`) |
| Branch `main` | `main`, `sha-<commit>` |

A release is a Git tag `vMAJOR.MINOR.PATCH` on `main`. The version in the app,
the images and the agent package is the tag without `v`, or `<branch>-<commit>`
for branch builds (no agent package then). Layers are cached in the registry
(`buildcache` tags). Packages that already exist are kept, so reruns succeed;
Forgejo does not overwrite a published version.

Runner and repository setup:

- A runner with the labels `ubuntu-latest` and `docker` (forgejo-runner with
  the Kubernetes plugin: every job is its own pod). Every job runs in the image
  `node:24-trixie` (the current actions need Node 24), so the image behind the
  label does not matter. The image job runs on `docker`: its pod has a
  Docker-in-Docker sidecar with `DOCKER_HOST`, `DOCKER_TLS_VERIFY` and
  `DOCKER_CERT_PATH` preset; the job installs only the Docker CLI. Images are
  amd64 only; for an arm64 agent build it locally with `compose.app.yml`
  (the Dockerfile itself supports arm64).
  `services:` (Valkey) run as separate pods next to the job pod.
- Actions use short names (`actions/checkout@v7`, `docker/build-push-action@v7`,
  …); Forgejo resolves them on data.forgejo.org, which mirrors all of them, so
  no full URLs are needed. The runner needs outbound access to it.
- Configure a Forgejo Authorized Integration of type **Forgejo Actions (Local)**
  for this repository, with package read/write (`write:package`). Set the
  workflow filename to `build.yml` (or leave it empty); set the Git reference to
  `{refs/heads/main,refs/tags/v*}` and allow `push` and `workflow_dispatch`.
- Store its generated Audience as the Actions variable `REGISTRY_AUDIENCE`.
  The workflow requests masked, short-lived OIDC tokens before publishing;
  no personal token or `REGISTRY_USER` is needed. Without the audience, image
  and agent-package jobs are skipped; checks still run. The station repository
  needs an integration and variable of its own (README there).
  The integration owner must have write access to the package namespace.
  See [Authorized Integrations](https://forgejo.org/docs/latest/user/api/authorized-integrations/).
- OIDC credentials normally expire after one hour. Container builds and pushes
  must finish within the server's configured token lifetime.
- Packages belong to the user or organization that owns the repository; set
  their visibility and link them to the repository in Forgejo.

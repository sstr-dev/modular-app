# Update and Migration

[Runbooks](README.md) · [Installation and operations](../operations/operations.md) · [Containers and CI](../operations/containers-and-ci.md)

Updates replace code and frontend and apply database migrations. API startup
does not migrate; migrations run as a separate step, exactly once.

```mermaid
flowchart TB
    backup["Back up database and files"]
    stop["Stop Beat, API, workers, monitor"]
    deps["Install dependencies<br/>or pull the new image"]
    migrate["Apply migrations<br/>alembic upgrade head"]
    build["Build the frontend<br/>(source installs)"]
    start["Start all processes<br/>on the same version"]
    verify["Verify"]
    rollback["Roll back:<br/>alembic downgrade or restore backup"]

    backup --> stop --> deps --> migrate --> build --> start --> verify
    verify -. "problem" .-> rollback
```

## Before

- Read the release notes for changed settings.
- [Back up](backup-and-restore.md) the database and files.
- Make sure no second instance migrates at the same time.

## Steps: Source Installation

From the repository root after updating the checkout:

```sh
cd backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python -m app.initial_data   # creates missing bootstrap data only
cd ..
bun install --frozen-lockfile
bun run --filter frontend build
```

Then start API, worker, Beat (and the monitor, if used).

## Steps: Containers

1. Pull the new image tag for all roles.
2. Run the `migrate` role once (`alembic upgrade head` and initial data, then
   exit).
3. Start `api`, `worker` and `beat` from the same tag.

## Verify

- `alembic current` shows the head revision.
- Login, printer overview and **App settings** load; the version in the footer
  matches.
- Agents and stations reconnect; the agent list shows their versions.

## Roll Back

- A migration with a working `downgrade`: start the old version's code only
  after `uv run --locked alembic downgrade <revision>` from the **new** code.
- Otherwise restore the database backup taken before the update and start the
  old version.
- Never edit an applied migration; fix forward with a new one.

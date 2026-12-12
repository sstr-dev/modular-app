# SQLite to PostgreSQL

[Runbooks](README.md) · [Installation and operations](../operations/operations.md#setup-builds-and-script-ownership) · [Settings](../reference/settings.md#api-database-and-logs)

`scripts/transfer_database.py` copies the complete application database
between SQLite and PostgreSQL (both directions). The source must be at the
Alembic head.

```mermaid
flowchart LR
    source[("Source<br/>SQLite at head")]
    target[("Target<br/>empty PostgreSQL")]
    rehearsal["Rehearsal copy<br/>app keeps running"]
    cutover["Final copy<br/>writers stopped"]
    switch["DATABASE_URL to target,<br/>start processes"]

    source --> rehearsal --> target
    source --> cutover --> target
    target --> switch
```

## Before

- Bring the source to the head revision: `uv run --locked alembic upgrade head`.
- Create an empty target database. A full transfer needs a target without
  tables; `--data-only` uses a target that is already at head.
- [Back up](backup-and-restore.md) the source.

## Steps

From the repository root:

```sh
uv run --project backend python scripts/transfer_database.py --help

# rehearsal while the app runs
uv run --project backend python scripts/transfer_database.py \
  --source "sqlite+aiosqlite:///data/app.db" \
  --target "postgresql+psycopg://user:pass@host/db"
```

For the final cutover stop Beat, API, workers and the monitor, drop and
recreate the target (or use `--data-only --replace-data` on a target at head),
run the transfer again, set `DATABASE_URL` to the target and start the
processes. `SOURCE_DATABASE_URL` and `TARGET_DATABASE_URL` can replace the
options; without a target, `DATABASE_URL` from the settings is used.

## Verify

- `alembic current` on the target shows the head revision.
- Login, printers, recorded prints and assets are present; counts match the
  source.

## Roll Back

Point `DATABASE_URL` back to the untouched source and start the processes.

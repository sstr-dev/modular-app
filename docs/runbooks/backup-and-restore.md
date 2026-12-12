# Backup and Restore

[Runbooks](README.md) · [Installation and operations](../operations/operations.md#stopping-updating-and-backups) · [Printers → Backup](../guide/printers.md#backup-and-restore)

A complete backup consists of the database, the blob store and the files
outside it. The printer backup in the UI is an additional, additive export of
the print-farm data; it does not replace a database backup.

```mermaid
flowchart LR
    db[("Database")]
    blobs[("Blob store<br/>local or S3")]
    files["WEBAPPS_ROOT, PLUGINS_DIR,<br/>.env, broker data"]
    zip["Printer backup ZIP<br/>(UI, superusers)"]
    archive["Backup location"]
    check["Integrity check<br/>App settings → Storage"]

    db --> archive
    blobs --> archive
    files --> archive
    zip --> archive
    archive --> check
```

## What to Back Up

| Part | How | Notes |
| --- | --- | --- |
| Database | SQLite: copy with `sqlite3 <db> ".backup <file>"`; PostgreSQL: `pg_dump` | Consistent snapshot while the app runs |
| Blob store | Local: copy `STORAGE_DIR`; S3: bucket versioning or a copy of the bucket | Print files, media, images, documents, firmware |
| Other files | `WEBAPPS_ROOT`, `PLUGINS_DIR`, `.env`, persistent broker data | Keep `.env` (with `SECRET_KEY`, `DB_ENC_KEY`, `OIDC_ENC_KEY`) separate and protected |
| Printer backup | **Printer management → Backup** (JSON or ZIP with print files) | Additive restore; credentials only if chosen, then in plain text |

Without the same `DB_ENC_KEY` and `OIDC_ENC_KEY`, stored secrets (integration
tokens, OIDC client secrets, station command keys) cannot be decrypted after a
restore and must be entered again.

## Restore

1. Stop Beat, the API, workers and the event monitor
   ([orderly shutdown](../operations/operations.md#stopping-updating-and-backups)).
2. Restore the database and the blob store from the same point in time.
3. Restore `.env`, `WEBAPPS_ROOT` and `PLUGINS_DIR`.
4. From `backend/`: `uv run --locked alembic upgrade head` (the backup may be
   older than the code), then start the processes.
5. Run **App settings → Storage → Integrity → Check**, with *Verify content
   hashes* if time allows.

## Verify

- Login works, printers and recorded prints are visible.
- The integrity check reports no missing contents. Checks do not repair
  anything: restore missing files from a valid archive.
- Agents and stations reconnect on their own (their credentials are in the
  database).

## Printer Backup Only

**Restore** in Printer management adds missing records and skips existing ones;
*Overwrite existing records* updates them, except printer connection settings.
Nothing is deleted. Printers restored without credentials need their API keys
again. Verify restores in a separate environment first.

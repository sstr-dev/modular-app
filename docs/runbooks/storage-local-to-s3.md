# Storage from Local to S3

[Runbooks](README.md) · [Print files → storage](../guide/print-files.md) · [Settings → File storage](../reference/settings.md#file-storage)

`app.core.storage.migrate` copies blobs from a local storage directory into the
configured backend. The source is never modified, already present blobs are
skipped, so the command can be repeated.

```mermaid
flowchart LR
    local[("Local STORAGE_DIR")]
    configure["Set S3_* and<br/>STORAGE_BACKEND=s3"]
    copy["storage.migrate<br/>SHA-256 checked"]
    s3[("S3 bucket")]
    again["Stop the app,<br/>run it once more"]
    restart["Start with S3"]

    configure --> copy
    local --> copy --> s3
    copy --> again --> restart
```

## Steps

1. Set the `S3_*` variables and `STORAGE_BACKEND=s3` in the environment of the
   migration command (the running app may keep the old settings for now).
2. Preview and copy, from `backend/`:

   ```sh
   uv run python -m app.core.storage.migrate --dry-run
   uv run python -m app.core.storage.migrate            # --source DIR if not STORAGE_DIR
   ```

   In containers: run the image with `python -m app.core.storage.migrate`.
3. Stop the app, run the command once more for blobs written meanwhile.
4. Start all processes with the S3 settings.

## Verify

- **App settings → Storage** shows the S3 backend; **Integrity → Check**
  reports no missing contents.
- Print files, camera media and asset images open.
- Files reported as corrupt (hash mismatch) were not copied; restore them from
  a backup.

## Roll Back

Set `STORAGE_BACKEND` back to `local` with the unchanged `STORAGE_DIR` and
restart. Blobs written to S3 after the switch exist only there; there is no
copy tool from S3 back to local yet.

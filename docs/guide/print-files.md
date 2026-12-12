# Print files

[Documentation](../README.md) · [Printers](printers.md) · [Agents](agents.md)

**Print files** (`printers:read`; upload, edit, delete and send with
`printers:operate`) stores sliced `.gcode` and Prusa binary `.bgcode` files in
the file storage (see below; limit `PRINT_FILE_MAX_BYTES`).
On upload, slicer comments from PrusaSlicer, OrcaSlicer/Bambu Studio and Cura (or
the `.bgcode` metadata blocks) provide printer model, material, estimated time,
filament and layer height. Multi-tool files also record material, color and
usage per tool (`tools`); totals are the sum over all tools. Compressed `.bgcode`
metadata must use Deflate (PrusaSlicer's default); Heatshrink metadata is
skipped. A file name starting with `12x ` sets 12 parts per plate. Missing
values can be edited.

**Send** (from the file list or *Print file…* on a printer) asks the printer's
agent to download the file and upload it to Moonraker, optionally starting the
print. The request waits up to `PRINT_SEND_TIMEOUT_SECONDS`. The dialog warns
when model or loaded material differ from the file's metadata, or the printer is
busy or held. Requirements:

- `<provider>.print_file` (e.g. `moonraker.print_file`, `prusalink.print_file`) in the instance's `allowed_actions` and an updated agent.
- The agent must reach the backend. The download URL uses the URL the browser
  used, or `PRINT_FILES_PUBLIC_URL` (e.g. `http://192.168.1.10:8000`) when agents
  reach the backend under another address.
- Downloads are authorized by a signed token valid for 15 minutes. The URL is
  part of the queued command and visible to administrators in agent messages.

## File storage

Contents are stored once per SHA-256 in the backend chosen by `STORAGE_BACKEND`:
`local` (directory `STORAGE_DIR`, can be a NAS mount) or `s3` (S3-compatible:
AWS, MinIO, Garage, Hetzner; `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_PREFIX`, keys,
`S3_ADDRESSING_STYLE`). Downloads always go through the backend, so agents only
need to reach the app. Uploads are staged locally (`STORAGE_STAGING_DIR`) to
compute the hash. **App settings → Storage** shows backend, location, files and
size per namespace and free disk space; settings are environment-only.

To move to S3: set the `S3_*` variables and `STORAGE_BACKEND=s3`, run
`uv run python -m app.core.storage.migrate` (`--dry-run` to preview, `--source`
for another directory) and restart. Existing blobs are skipped, so the command
can be repeated after stopping the app; each file is checked against its hash
and the local copy is left untouched.

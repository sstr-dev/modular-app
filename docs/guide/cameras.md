# Cameras, snapshots and timelapses

[Documentation](../README.md) · [Printers](printers.md) · [Settings](../reference/settings.md)

Each printer can have up to 8 cameras. The *Camera* tab on the printer page
shows them live; recorded prints keep a snapshot and an optional timelapse.

## Adding a camera

Superusers add and edit cameras in the printer's *Camera* tab (the tab is
shown to superusers even before a camera exists). The backend reads each camera
once for all viewers, so it must reach the URLs:

| Field | Meaning |
| --- | --- |
| Stream URL | MJPEG stream (e.g. a Moonraker/crowsnest `?action=stream` URL) |
| Snapshot URL | Single JPEG; used for snapshots, and polled once per second for the live view when no stream URL is set |
| User name / password, auth | Optional `basic` or `digest` login; do not put credentials into the URL |
| Rotation, flip horizontal/vertical | Orientation of the image |
| Snapshot when a print ends | Stores one image per print (default on) |
| Timelapse | Records frames while printing, every *interval* seconds (5–3600, default 30) or once per layer change (`layer`, printers that report layers such as Moonraker; the interval applies while no layer is known) |

At least one URL is required. For Moonraker printers the dialog suggests the
webcams configured in Moonraker. **Test** fetches one image through the server.

The browser never sees a camera's address or password: images and streams go
through the backend (`/api/v1/printer-cameras/{printer}/{camera}/snapshot` and
`/stream`, `printers:read` + `printers:details`). Passwords are stored encrypted
with `DB_ENC_KEY`.

## Snapshots and timelapses

The API process checks open prints regularly and keeps one capture per
timelapse camera. Frames are appended to `TIMELAPSE_DIR/<print>/<camera>.mjpeg`
(default `../data/timelapse`), so a restart continues the file.

When a print ends (completed, failed or cancelled), the server stores the
snapshots and renders the timelapses: MP4 when `ffmpeg` is installed on the
server, otherwise the frames as MJPEG (played in the app, opens in VLC). In
containers, run the api from the `-ffmpeg` image variant (`API_IMAGE_VARIANT=-ffmpeg`,
see [Containers](../operations/containers-and-ci.md#compose)). Frames
of prints that ended while the server was down are rendered by the next check.
Images and videos are kept in the blob storage (namespace `print-media`) and
shown with the recorded print in **Print history** and the printer's
*Job history* tab. Cameras that do not answer are skipped and logged.

Timelapses need disk space for the frames until the print ends; keep
`TIMELAPSE_DIR` on a local disk.

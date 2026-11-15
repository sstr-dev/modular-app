"""Camera images of prints: a snapshot when a print ends, and timelapses.

`PrintCapture` runs in the API process:

- Every CHECK_SECONDS it looks at open prints and keeps one capture task per
  timelapse camera of their printers. Frames are appended to
  `TIMELAPSE_DIR/<job>/<camera>.mjpeg`, so a restart continues the file.
- When a print ends (completed, failed, cancelled) it stores a snapshot of
  every camera with `snapshot_on_finish` and renders the timelapses: MP4 when
  ffmpeg is installed on the server, else the frames as MJPEG (played by the
  app, opened by VLC). Frame files of prints that ended while the process
  was down are rendered by the next check.

Images go to blob storage (namespace `print-media`) with a `PrintMedia` row
per image or video. Cameras that do not answer are skipped (logged).
"""

import asyncio
import contextlib
import io
import logging
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import storage
from app.core.database import commit
from app.core.event_bus import EventBus, EventScope
from app.modules.printers.camera import config
from app.modules.printers.camera.config import CameraStored
from app.modules.printers.camera.feed import (
    CameraError,
    content_type,
    hub,
    split_jpegs,
)
from app.modules.printers.config import get_settings
from app.modules.printers.models import Printer, PrintJob, PrintMedia

logger = logging.getLogger(__name__)

NAMESPACE = "print-media"
END_EVENTS = (
    "printers.print_completed",
    "printers.print_failed",
    "printers.print_cancelled",
)
CHECK_SECONDS = 15.0
# Layer-change timelapses look at the printer's current layer this often.
LAYER_POLL_SECONDS = 2.0
TIMELAPSE_FPS = 24
RENDER_SECONDS = 1800
MAX_MEDIA_BYTES = 8 * 1024**3
MJPEG = "video/x-motion-jpeg"


def frames_dir() -> Path:
    return get_settings().TIMELAPSE_DIR


def frames_file(job_id: uuid.UUID, camera_id: str) -> Path:
    return frames_dir() / str(job_id) / f"{camera_id}.mjpeg"


def count_frames(path: Path) -> int:
    count, buffer = 0, bytearray()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            buffer += chunk
            count += len(split_jpegs(buffer))
    return count


async def render(path: Path) -> tuple[Path, str, int] | None:
    """(file, media type, frames) of a timelapse; None without frames."""
    frames = await asyncio.to_thread(count_frames, path)
    if frames == 0:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and frames > 1:
        target = path.with_suffix(".mp4")
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-loglevel",
            "error",
            "-y",
            "-f",
            "mjpeg",
            "-framerate",
            str(TIMELAPSE_FPS),
            "-i",
            str(path),
            # H.264 needs even dimensions.
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(target),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(RENDER_SECONDS):
                _out, error = await process.communicate()
        except TimeoutError:
            process.kill()
            error = b"timeout"
        if process.returncode == 0 and target.is_file():
            return target, "video/mp4", frames
        logger.warning(
            "Timelapse rendering failed, keeping MJPEG: %s",
            error.decode(errors="replace")[-300:] if error else process.returncode,
        )
    return path, MJPEG, frames


async def store_media(
    session: AsyncSession,
    source: BinaryIO,
    *,
    job_id: uuid.UUID,
    camera: CameraStored | None,
    camera_id: str,
    kind: str,
    media_type: str,
    frames: int | None = None,
) -> PrintMedia:
    async with storage.stage(source, MAX_MEDIA_BYTES) as staged:
        await storage.commit(NAMESPACE, staged)
        media = PrintMedia(
            job_id=job_id,
            camera_id=camera_id,
            camera_name=camera.name if camera else "Camera",
            kind=kind,
            media_type=media_type,
            sha256=staged.sha256,
            size=staged.size,
            frames=frames,
        )
    session.add(media)
    return media


class PrintCapture:
    """Timelapse capture and print-end snapshots (API process)."""

    def __init__(self, bus: EventBus, sessions: Callable[[], AsyncSession]):
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        for name in END_EVENTS:
            self.scope.subscribe(name, self.receive)
        self.captures: dict[tuple[uuid.UUID, str], asyncio.Task[None]] = {}
        self.finishing: dict[uuid.UUID, asyncio.Task[None]] = {}
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def receive(self, _event: str, data: Any, _caller: str | None = None) -> None:
        self._finish_later(data.job_id, snapshots=True)

    def _finish_later(self, job_id: uuid.UUID, *, snapshots: bool) -> None:
        if job_id not in self.finishing:
            self.finishing[job_id] = asyncio.create_task(
                self._finish(job_id, snapshots)
            )

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception as exc:
                logger.warning("Print capture check failed (%s)", type(exc).__name__)
            await asyncio.sleep(CHECK_SECONDS)

    async def check(self) -> None:
        """Start and stop timelapse captures; render leftovers of ended prints."""
        async with self.sessions() as session:
            jobs = (
                await session.exec(
                    select(PrintJob).where(col(PrintJob.finished_at).is_(None))
                )
            ).all()
            wanted: dict[tuple[uuid.UUID, str], tuple[uuid.UUID, CameraStored]] = {}
            for job in jobs:
                printer = await session.get(Printer, job.printer_id)
                if printer is None:
                    continue
                for camera in config.stored(printer.cameras):
                    if camera.timelapse:
                        wanted[(job.id, camera.id)] = (printer.id, camera)
        open_jobs = {job.id for job in jobs}
        for key, task in list(self.captures.items()):
            current = wanted.get(key)
            if current is None or task.done():
                task.cancel()
                del self.captures[key]
        for key, (printer_id, camera) in wanted.items():
            if key not in self.captures and key[0] not in self.finishing:
                self.captures[key] = asyncio.create_task(
                    self._capture(key[0], printer_id, camera)
                )
        root = frames_dir()
        if root.is_dir():
            for entry in root.iterdir():
                with contextlib.suppress(ValueError):
                    job_id = uuid.UUID(entry.name)
                    # Ended while not running: the camera shows a later
                    # moment now, so only the timelapse is stored.
                    if job_id not in open_jobs:
                        self._finish_later(job_id, snapshots=False)

    async def current_layer(self, printer_id: uuid.UUID) -> int | None:
        """Layer the printer reports for the running print (live data)."""
        from app.modules.printers.dashboard.overview import overview

        async with self.sessions() as session:
            board = await overview(session, 0, 1, None, printer_id, True)
        view = board.data[0] if board.data else None
        return view.current_layer if view and view.connection == "online" else None

    async def _capture(
        self, job_id: uuid.UUID, printer_id: uuid.UUID, camera: CameraStored
    ) -> None:
        path = frames_file(job_id, camera.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            source = config.source(camera, camera.password)
        except CameraError as exc:
            logger.warning("Timelapse of %s: %s", camera.name, exc)
            return

        async def take() -> None:
            try:
                frame = await hub.feed((printer_id, camera.id), source).snapshot()
                if content_type(frame) == "image/jpeg":
                    with path.open("ab") as target:
                        await asyncio.to_thread(target.write, frame)
            except CameraError as exc:
                logger.info("Timelapse frame of %s skipped: %s", camera.name, exc)

        if camera.timelapse_mode != "layer":
            while True:
                await take()
                await asyncio.sleep(camera.timelapse_interval_s)
        # One image per layer change; by interval while no layer is reported.
        last_layer: int | None = None
        last_frame = 0.0
        loop = asyncio.get_running_loop()
        while True:
            try:
                layer = await self.current_layer(printer_id)
            except Exception as exc:
                logger.info("Layer of %s unknown (%s)", camera.name, type(exc).__name__)
                layer = None
            now = loop.time()
            if layer is not None:
                if layer != last_layer:
                    last_layer = layer
                    await take()
                    last_frame = now
            elif now - last_frame >= camera.timelapse_interval_s:
                await take()
                last_frame = now
            await asyncio.sleep(LAYER_POLL_SECONDS)

    async def _finish(self, job_id: uuid.UUID, snapshots: bool) -> None:
        try:
            for key in [key for key in self.captures if key[0] == job_id]:
                self.captures.pop(key).cancel()
            await self._store(job_id, snapshots)
        except Exception as exc:
            logger.warning("Print media of %s failed (%s)", job_id, type(exc).__name__)
        finally:
            self.finishing.pop(job_id, None)

    async def _store(self, job_id: uuid.UUID, snapshots: bool) -> None:
        folder = frames_dir() / str(job_id)
        async with self.sessions() as session:
            job = await session.get(PrintJob, job_id)
            if job is None or job.finished_at is None:
                if job is None:
                    shutil.rmtree(folder, ignore_errors=True)
                return
            printer = await session.get(Printer, job.printer_id)
            cameras = (
                {cam.id: cam for cam in config.stored(printer.cameras)}
                if printer
                else {}
            )
            done = {
                (media.camera_id, media.kind)
                for media in (
                    await session.exec(
                        select(PrintMedia).where(PrintMedia.job_id == job_id)
                    )
                ).all()
            }
            for camera in cameras.values() if snapshots else []:
                if not camera.snapshot_on_finish or (camera.id, "snapshot") in done:
                    continue
                try:
                    source = config.source(camera, camera.password)
                    frame = await hub.feed(
                        (job.printer_id, camera.id), source
                    ).snapshot()
                except CameraError as exc:
                    logger.info(
                        "Print-end snapshot of %s skipped: %s", camera.name, exc
                    )
                    continue
                await store_media(
                    session,
                    io.BytesIO(frame),
                    job_id=job_id,
                    camera=camera,
                    camera_id=camera.id,
                    kind="snapshot",
                    media_type=content_type(frame),
                )
            for path in sorted(folder.glob("*.mjpeg")) if folder.is_dir() else []:
                camera_id = path.stem
                if (camera_id, "timelapse") in done:
                    continue
                rendered = await render(path)
                if rendered is None:
                    continue
                file, media_type, frames = rendered
                with file.open("rb") as source_file:
                    await store_media(
                        session,
                        source_file,
                        job_id=job_id,
                        camera=cameras.get(camera_id),
                        camera_id=camera_id,
                        kind="timelapse",
                        media_type=media_type,
                        frames=frames,
                    )
            await commit(session)
        shutil.rmtree(folder, ignore_errors=True)

    async def close(self) -> None:
        self.scope.close()
        tasks = [
            *self.captures.values(),
            *self.finishing.values(),
            *([self.task] if self.task else []),
        ]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

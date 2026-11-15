"""Camera feeds: one upstream connection per camera, shared by all viewers.

Printer cameras often accept only one or two clients, so every printer gets a
`Feed` that reads its camera once (MJPEG stream, else snapshots polled every
`SNAPSHOT_INTERVAL`) and hands the newest frame to any number of viewers. A
feed stops reading `IDLE_SECONDS` after its last viewer left. Feeds live in
the API process; each process reads a camera on its own.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from functools import partial
from typing import Literal

import httpx2 as httpx

logger = logging.getLogger(__name__)

SNAPSHOT_INTERVAL = 1.0
IDLE_SECONDS = 10.0
FIRST_FRAME_SECONDS = 10.0
# A snapshot younger than this is served from the feed.
MAX_SNAPSHOT_AGE = 2.0
MAX_FRAME_BYTES = 8 * 1024 * 1024
CONNECT_SECONDS = 5.0
READ_SECONDS = 15.0
RETRY_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
SOI, EOI = b"\xff\xd8", b"\xff\xd9"


class CameraError(Exception):
    """The camera is unreachable or sent no image."""


@dataclass(frozen=True)
class Source:
    stream_url: str | None
    snapshot_url: str | None
    username: str | None = None
    password: str | None = None
    auth: Literal["basic", "digest"] = "basic"

    def client(self) -> httpx.AsyncClient:
        auth: httpx.Auth | None = None
        if self.username:
            cls = httpx.DigestAuth if self.auth == "digest" else httpx.BasicAuth
            auth = cls(self.username, self.password or "")
        return httpx.AsyncClient(
            auth=auth,
            timeout=httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS),
            follow_redirects=True,
            trust_env=False,
        )


def content_type(frame: bytes) -> str:
    if frame.startswith(b"\x89PNG"):
        return "image/png"
    if frame.startswith(b"RIFF") and frame[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _describe(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, CameraError):
        return str(exc)
    return type(exc).__name__


def split_jpegs(buffer: bytearray) -> list[bytes]:
    """Complete JPEG frames at the start of an MJPEG buffer (consumed from it).

    Frames are found by their start/end markers, so any multipart boundary
    and missing Content-Length headers work.
    """
    frames: list[bytes] = []
    while True:
        start = buffer.find(SOI)
        if start < 0:
            del buffer[:-1]  # keep a possible first marker byte
            return frames
        end = buffer.find(EOI, start + 2)
        if end < 0:
            del buffer[:start]
            if len(buffer) > MAX_FRAME_BYTES:
                raise CameraError("Frame too large or not a JPEG stream")
            return frames
        frames.append(bytes(buffer[start : end + 2]))
        del buffer[: end + 2]


async def fetch_snapshot(source: Source, client: httpx.AsyncClient) -> bytes:
    assert source.snapshot_url
    response = await client.get(source.snapshot_url)
    response.raise_for_status()
    if not response.content:
        raise CameraError("Empty snapshot")
    if len(response.content) > MAX_FRAME_BYTES:
        raise CameraError("Snapshot too large")
    return response.content


async def read_frames(source: Source) -> AsyncIterator[bytes]:
    """Frames from the camera until an error (raised) or the caller stops."""
    async with source.client() as client:
        if source.stream_url:
            async with client.stream("GET", source.stream_url) as response:
                response.raise_for_status()
                buffer = bytearray()
                async for chunk in response.aiter_bytes():
                    buffer += chunk
                    for frame in split_jpegs(buffer):
                        yield frame
            raise CameraError("Stream ended")
        while True:
            started = time.monotonic()
            yield await fetch_snapshot(source, client)
            await asyncio.sleep(
                max(0.0, SNAPSHOT_INTERVAL - (time.monotonic() - started))
            )


async def probe(source: Source) -> bytes:
    """One frame, without a feed (testing a configuration)."""
    try:
        async with asyncio.timeout(FIRST_FRAME_SECONDS):
            if source.snapshot_url:
                async with source.client() as client:
                    return await fetch_snapshot(source, client)
            async for frame in read_frames(source):
                return frame
    except TimeoutError:
        raise CameraError("No image within 10 s") from None
    except (httpx.HTTPError, CameraError) as exc:
        raise CameraError(f"Camera unreachable ({_describe(exc)})") from exc
    raise CameraError("No image")


class Feed:
    def __init__(self, source: Source):
        self.source = source
        self.frame: bytes | None = None
        self.frame_at = 0.0
        self.seq = 0
        self.error: str | None = None
        self.viewers = 0
        self.closed = False
        self.idle_since = time.monotonic()
        self.task: asyncio.Task[None] | None = None
        self.changed = asyncio.Condition()
        self._snapshot_lock = asyncio.Lock()

    async def _publish(self, frame: bytes) -> None:
        async with self.changed:
            self.frame, self.frame_at, self.error = frame, time.monotonic(), None
            self.seq += 1
            self.changed.notify_all()

    async def _fail(self, message: str) -> None:
        async with self.changed:
            self.error = message
            self.changed.notify_all()

    def _moved(self, seen: int) -> bool:
        return self.seq != seen or self.closed

    def _idle(self) -> bool:
        return self.viewers == 0 and time.monotonic() - self.idle_since > IDLE_SECONDS

    async def _run(self) -> None:
        attempt = 0
        while not self._idle():
            try:
                async for frame in read_frames(self.source):
                    attempt = 0
                    await self._publish(frame)
                    if self._idle():
                        return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reported to viewers
                message = f"Camera unreachable ({_describe(exc)})"
                logger.info(
                    "%s: %s",
                    self.source.stream_url or self.source.snapshot_url,
                    message,
                )
                await self._fail(message)
            await asyncio.sleep(RETRY_SECONDS[min(attempt, len(RETRY_SECONDS) - 1)])
            attempt += 1

    def _start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._run())

    def stop(self) -> None:
        """Stop reading and end the viewers' streams (configuration changed)."""
        self.closed = True
        if self.task is not None:
            self.task.cancel()

        async def wake() -> None:
            async with self.changed:
                self.changed.notify_all()

        if self.viewers:
            asyncio.get_running_loop().create_task(wake())

    async def frames(self) -> AsyncGenerator[bytes]:
        """Every new frame while the caller iterates; raises CameraError when
        none arrives within FIRST_FRAME_SECONDS at the start."""
        self.viewers += 1
        self._start()
        try:
            seen = -1
            fresh = time.monotonic() - self.frame_at < MAX_SNAPSHOT_AGE
            if not (self.frame and fresh):
                seen = self.seq
                try:
                    async with asyncio.timeout(FIRST_FRAME_SECONDS):
                        async with self.changed:
                            await self.changed.wait_for(partial(self._moved, seen))
                except TimeoutError:
                    raise CameraError(self.error or "No image within 10 s") from None
            while not self.closed:
                if self.seq != seen and self.frame:
                    seen = self.seq
                    yield self.frame
                async with self.changed:
                    await self.changed.wait_for(partial(self._moved, seen))
        finally:
            self.viewers -= 1
            self.idle_since = time.monotonic()

    async def snapshot(self) -> bytes:
        """The newest frame if recent, else a fresh one."""
        if self.frame and time.monotonic() - self.frame_at < MAX_SNAPSHOT_AGE:
            return self.frame
        async with self._snapshot_lock:
            if self.frame and time.monotonic() - self.frame_at < MAX_SNAPSHOT_AGE:
                return self.frame
            if self.source.snapshot_url and self.viewers == 0:
                # One request instead of starting the polling feed.
                frame = await probe(self.source)
                await self._publish(frame)
                return frame
        stream = self.frames()
        try:
            return await anext(stream)
        except StopAsyncIteration:
            # The feed was replaced (camera settings saved) while waiting.
            raise CameraError("The camera settings changed; try again") from None
        finally:
            await stream.aclose()


class Hub:
    """Feeds by (printer, camera); a changed configuration replaces the feed."""

    def __init__(self) -> None:
        self.feeds: dict[tuple[uuid.UUID, str], Feed] = {}

    def feed(self, key: tuple[uuid.UUID, str], source: Source) -> Feed:
        current = self.feeds.get(key)
        if current is None or current.source != source:
            if current is not None:
                current.stop()
            current = self.feeds[key] = Feed(source)
        return current

    def drop(self, printer_id: uuid.UUID, camera_id: str | None = None) -> None:
        """Stop the printer's feeds (or one camera's)."""
        for key in list(self.feeds):
            if key[0] == printer_id and camera_id in (None, key[1]):
                self.feeds.pop(key).stop()

    def close(self) -> None:
        for feed in self.feeds.values():
            feed.stop()
        self.feeds.clear()


hub = Hub()

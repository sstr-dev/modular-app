"""Module-scoped HTTP file streaming. File bytes never enter Redis or SQLite."""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx

logger = logging.getLogger("agent.transfers")
type Progress = Callable[[dict[str, Any]], Awaitable[None]]


async def disk(function, *args):
    """Finish an in-flight file operation before cancellation closes its handle."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        result = await task
        if hasattr(result, "close"):
            await asyncio.to_thread(result.close)
        raise


def validate_url(url: str) -> None:
    parts = urlsplit(url)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.fragment
    ):
        raise ValueError(
            "Transfer requires an HTTP(S) URL without embedded credentials"
        )


def checksum(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass
class Transfer:
    id: uuid.UUID
    state: str = "queued"
    transferred: int = 0
    total: int | None = None
    task: asyncio.Task | None = None

    def status(self) -> dict[str, Any]:
        return {
            "transfer_id": str(self.id),
            "state": self.state,
            "bytes": self.transferred,
            "total": self.total,
        }


class TransferManager:
    """Trusted modules choose allowed destinations and supply their credentials.

    Call start_download/start_upload from a module command and return the ID.
    Expose status/cancel through separately allowed module actions. Downloads can
    resume after cancellation or restart; generic HTTP uploads are never replayed.
    """

    def __init__(
        self, directory: Path, *, chunk_bytes: int = 1024 * 1024, concurrency: int = 2
    ):
        self.directory = directory
        self.chunk_bytes = chunk_bytes
        self.slots = asyncio.Semaphore(concurrency)
        self.records: dict[uuid.UUID, Transfer] = {}

    def _paths(self, identity: uuid.UUID) -> tuple[Path, Path, Path]:
        identity = uuid.UUID(str(identity))
        return (
            self.directory / f"{identity}.part",
            self.directory / f"{identity}.data",
            self.directory / f"{identity}.json",
        )

    def _save(self, path: Path, metadata: dict[str, Any]) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        with os.fdopen(
            os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w"
        ) as handle:
            json.dump(metadata, handle)
        temporary.replace(path)

    def _load(
        self, identity: uuid.UUID, source: str, expected: str | None
    ) -> dict[str, Any]:
        partial, complete, metadata_path = self._paths(identity)
        metadata = (
            json.loads(metadata_path.read_text())
            if metadata_path.exists()
            else {"source": source, "sha256": expected, "etag": None, "complete": False}
        )
        if metadata["source"] != source or metadata["sha256"] != expected:
            raise ValueError("Transfer ID belongs to another source or checksum")
        self._save(metadata_path, metadata)
        if not complete.exists():
            metadata["complete"] = False
        if partial.exists() and not metadata.get("etag"):
            partial.unlink()
        return metadata

    def _start(
        self,
        identity: uuid.UUID,
        operation,
        timeout_seconds: float,
        progress: Progress | None,
    ) -> uuid.UUID:
        if timeout_seconds <= 0:
            raise ValueError("Transfer deadline must be positive")
        identity = uuid.UUID(str(identity))
        previous = self.records.get(identity)
        if previous and previous.task and not previous.task.done():
            raise ValueError("Transfer already running")
        if previous is None and len(self.records) >= 100:
            raise ValueError("Transfer registry full; remove completed transfers")
        record = Transfer(identity)
        self.records[identity] = record

        async def run():
            try:
                async with asyncio.timeout(timeout_seconds):
                    async with self.slots:
                        return await operation(record)
            except asyncio.CancelledError:
                record.state = "unknown" if record.state == "uploading" else "cancelled"
                raise
            except Exception as exc:
                record.state = "unknown" if record.state == "uploading" else "failed"
                logger.warning("Transfer failed (%s)", type(exc).__name__)
                raise
            finally:
                await self._progress(record, progress)

        record.task = asyncio.create_task(run(), name=f"agent-transfer-{identity}")
        # Consume errors when a module uses status polling instead of wait().
        record.task.add_done_callback(
            lambda task: None if task.cancelled() else task.exception()
        )
        return identity

    async def _progress(self, record: Transfer, callback: Progress | None) -> None:
        if callback:
            try:
                async with asyncio.timeout(5):
                    await callback(record.status())
            except Exception:
                logger.warning("Transfer progress callback failed")

    def start_download(
        self,
        url: str,
        *,
        transfer_id: uuid.UUID | None = None,
        sha256: str | None = None,
        headers: dict[str, str] | None = None,
        timeout_seconds: float = 3600,
        progress: Progress | None = None,
    ) -> uuid.UUID:
        validate_url(url)
        if sha256 is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
            raise ValueError("Expected SHA-256 must contain 64 hex digits")
        expected = sha256.lower() if sha256 else None
        identity = transfer_id or uuid.uuid4()
        return self._start(
            identity,
            lambda record: self._download(
                record, url, expected, headers or {}, progress
            ),
            timeout_seconds,
            progress,
        )

    async def _download(
        self,
        record: Transfer,
        url: str,
        expected: str | None,
        headers: dict[str, str],
        progress: Progress | None,
    ) -> Path:
        partial, complete, metadata_path = self._paths(record.id)
        metadata = await disk(
            self._load, record.id, hashlib.sha256(url.encode()).hexdigest(), expected
        )
        if metadata["complete"]:
            record.state = "completed"
            record.transferred = record.total = (await disk(complete.stat)).st_size
            return complete
        offset = (await disk(partial.stat)).st_size if await disk(partial.exists) else 0
        record.state, record.transferred = "downloading", offset
        async with httpx.AsyncClient(
            timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            for attempt in range(2):
                request_headers = httpx.Headers(headers)
                for name in ("range", "if-range", "accept-encoding"):
                    request_headers.pop(name, None)
                request_headers["Accept-Encoding"] = "identity"
                if offset:
                    request_headers.update(
                        {"Range": f"bytes={offset}-", "If-Range": metadata["etag"]}
                    )
                async with client.stream(
                    "GET", url, headers=request_headers
                ) as response:
                    if response.status_code == 416 and offset and attempt == 0:
                        offset = 0
                        continue
                    response.raise_for_status()
                    if (
                        response.headers.get("content-encoding", "identity")
                        != "identity"
                    ):
                        raise ValueError(
                            "Compressed downloads cannot be resumed safely"
                        )
                    if response.status_code == 206:
                        match = re.fullmatch(
                            r"bytes (\d+)-(\d+)/(\d+)",
                            response.headers.get("content-range", ""),
                        )
                        if (
                            not match
                            or int(match[1]) != offset
                            or (
                                offset
                                and response.headers.get("etag") != metadata["etag"]
                            )
                        ):
                            raise ValueError("Invalid resumed download response")
                        record.total = int(match[3])
                        if int(match[2]) != record.total - 1:
                            raise ValueError("Incomplete range response")
                    elif response.status_code == 200:
                        offset = 0
                        record.total = (
                            int(response.headers["content-length"])
                            if "content-length" in response.headers
                            else None
                        )
                    else:
                        raise ValueError("Unexpected download response")
                    etag = response.headers.get("etag")
                    metadata["etag"] = (
                        etag if etag and not etag.startswith("W/") else None
                    )
                    record.transferred = offset
                    flags = (
                        os.O_WRONLY
                        | os.O_CREAT
                        | (os.O_APPEND if offset else os.O_TRUNC)
                    )
                    handle = await disk(
                        lambda flags=flags: os.fdopen(
                            os.open(partial, flags, 0o600), "wb"
                        )
                    )
                    last_progress = 0.0
                    try:
                        await disk(self._save, metadata_path, metadata)
                        async for chunk in response.aiter_raw(self.chunk_bytes):
                            await disk(handle.write, chunk)
                            record.transferred += len(chunk)
                            if time.monotonic() - last_progress >= 1:
                                await self._progress(record, progress)
                                last_progress = time.monotonic()
                    finally:
                        await disk(handle.close)
                    break
        if record.total is not None and record.transferred != record.total:
            raise ValueError("Download size mismatch")
        if expected and await disk(checksum, partial) != expected:
            await disk(partial.unlink)
            raise ValueError("Download checksum mismatch")
        await disk(partial.replace, complete)
        metadata["complete"] = True
        await disk(self._save, metadata_path, metadata)
        record.state = "completed"
        return complete

    def start_upload(
        self,
        transfer_id: uuid.UUID,
        url: str,
        *,
        method: str = "PUT",
        headers: dict[str, str] | None = None,
        timeout_seconds: float = 3600,
        progress: Progress | None = None,
    ) -> uuid.UUID:
        validate_url(url)
        if method not in {"PUT", "POST"}:
            raise ValueError("Upload method must be PUT or POST")
        return self._start(
            transfer_id,
            lambda record: self._upload(record, url, method, headers or {}, progress),
            timeout_seconds,
            progress,
        )

    async def _upload(
        self,
        record: Transfer,
        url: str,
        method: str,
        headers: dict[str, str],
        progress: Progress | None,
    ) -> Path:
        _, path, _ = self._paths(record.id)
        record.total = (await disk(path.stat)).st_size
        record.state = "uploading"

        async def chunks():
            handle = await disk(path.open, "rb")
            last_progress = 0.0
            try:
                while chunk := await disk(handle.read, self.chunk_bytes):
                    yield chunk
                    record.transferred += len(chunk)
                    if time.monotonic() - last_progress >= 1:
                        await self._progress(record, progress)
                        last_progress = time.monotonic()
            finally:
                await disk(handle.close)

        request_headers = httpx.Headers(headers)
        request_headers["Content-Length"] = str(record.total)
        request_headers.pop("transfer-encoding", None)
        async with httpx.AsyncClient(
            timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            async with client.stream(
                method, url, headers=request_headers, content=chunks()
            ) as response:
                response.raise_for_status()
                if not 200 <= response.status_code < 300:
                    raise ValueError("Unexpected upload response")
        record.state = "completed"
        return path

    def status(self, transfer_id: uuid.UUID) -> dict[str, Any]:
        return self.records[transfer_id].status()

    async def wait(self, transfer_id: uuid.UUID) -> Path:
        task = self.records[transfer_id].task
        if task is None:
            raise ValueError("Transfer has no task")
        return await asyncio.shield(task)

    async def cancel(self, transfer_id: uuid.UUID) -> None:
        task = self.records[transfer_id].task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def remove(self, transfer_id: uuid.UUID) -> None:
        if transfer_id in self.records:
            await self.cancel(transfer_id)
        for path in self._paths(transfer_id):
            await disk(path.unlink, True)
        self.records.pop(transfer_id, None)

    async def close(self) -> None:
        tasks = [
            record.task
            for record in self.records.values()
            if record.task and not record.task.done()
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

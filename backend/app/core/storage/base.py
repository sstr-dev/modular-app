"""Blob store interface, staging and the local filesystem backend."""

import asyncio
import hashlib
import os
import re
import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import IO, Literal

from pydantic import Field, SecretStr, model_validator

from app.core.config import ModuleSettings
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError

CHUNK = 1024 * 1024
# Serialize uploads and explicit cleanup in the supported single API process.
MAINTENANCE_LOCK = asyncio.Lock()
BLOB_GRACE_PERIOD = timedelta(hours=1)
SHA256 = re.compile(r"^[0-9a-f]{64}$")
NAMESPACE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
# Namespaces whose blobs may be restored from backups.
NAMESPACES: set[str] = {
    "print-files",
    "print-media",
    "asset-images",
    "asset-documents",
}


class StorageSettings(ModuleSettings):
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    # Root of the local backend; relative paths resolve against backend/.
    STORAGE_DIR: Path = Path("../data/storage")
    # Local directory for uploads being hashed before they are stored; must be
    # on the same filesystem as STORAGE_DIR for atomic moves (default inside it).
    STORAGE_STAGING_DIR: Path | None = None
    STORAGE_MAX_STAGED_BYTES: int = Field(default=16 * 1024**3, ge=1024)
    # S3-compatible backend (AWS, MinIO, Garage, Hetzner, ...). Without keys
    # boto3's default credential chain applies (AWS_* variables, IAM role).
    S3_ENDPOINT_URL: str | None = None
    S3_REGION: str | None = None
    S3_BUCKET: str | None = None
    # Key prefix inside the bucket, e.g. "modular-app/"; empty uses the root.
    S3_PREFIX: str = ""
    S3_ACCESS_KEY_ID: str | None = None
    S3_SECRET_ACCESS_KEY: SecretStr | None = None
    # "path" suits most self-hosted servers; "virtual" is AWS's default.
    S3_ADDRESSING_STYLE: Literal["auto", "path", "virtual"] = "auto"
    S3_TIMEOUT_SECONDS: float = Field(default=30, gt=0, le=600)

    @model_validator(mode="after")
    def _s3_complete(self) -> StorageSettings:
        if self.STORAGE_BACKEND == "s3" and not self.S3_BUCKET:
            raise ValueError("STORAGE_BACKEND=s3 requires S3_BUCKET")
        if bool(self.S3_ACCESS_KEY_ID) != bool(self.S3_SECRET_ACCESS_KEY):
            raise ValueError("Set both S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY")
        if self.S3_PREFIX and not self.S3_PREFIX.endswith("/"):
            self.S3_PREFIX += "/"
        return self

    @property
    def staging_dir(self) -> Path:
        return self.STORAGE_STAGING_DIR or self.STORAGE_DIR / ".staging"


@lru_cache
def get_storage_settings() -> StorageSettings:
    return StorageSettings()


class BlobMissingError(DomainError):
    def __init__(self, key: str):
        super().__init__(status_code=404, detail="Stored file content is missing")
        self.key = key


def blob_key(namespace: str, sha256: str) -> str:
    if not NAMESPACE.match(namespace) or not SHA256.match(sha256):
        raise ValueError("Invalid blob namespace or hash")
    return f"{namespace}/{sha256[:2]}/{sha256}"


class BlobStore(ABC):
    @abstractmethod
    async def exists(self, key: str) -> bool: ...

    @abstractmethod
    async def write(self, key: str, path: Path) -> None:
        """Store a staged local file; the backend may move or copy it."""

    @abstractmethod
    def read(self, key: str) -> AsyncIterator[bytes]:
        """Content in chunks; raises BlobMissingError."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a blob; missing blobs are ignored."""

    @abstractmethod
    def blobs(self, namespace: str) -> AsyncIterator[tuple[str, int]]:
        """Keys and sizes of the stored blobs in a namespace."""

    @abstractmethod
    async def namespaces(self) -> list[str]:
        """Namespaces holding at least one blob (may include empty ones)."""

    @abstractmethod
    def describe(self) -> str:
        """Where blobs are stored, without credentials."""

    @abstractmethod
    async def check(self) -> None:
        """Raise when the backend is unreachable or not writable."""

    async def modified_at(self, key: str) -> datetime | None:
        """Last modification time; unknown timestamps are never cleanup candidates."""
        return None

    def local_path(self, key: str) -> Path | None:
        """Filesystem path for efficient serving; None for remote backends."""
        return None


def is_blob_key(key: str) -> bool:
    parts = key.split("/")
    return (
        len(parts) == 3
        and bool(NAMESPACE.match(parts[0]))
        and bool(SHA256.match(parts[2]))
        and parts[1] == parts[2][:2]
    )


class LocalStore(BlobStore):
    def __init__(self, root: Path):
        self.root = root

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("Blob key outside the storage root")
        return path

    def local_path(self, key: str) -> Path | None:
        return self._path(key)

    async def modified_at(self, key: str) -> datetime | None:
        try:
            stat = await asyncio.to_thread(self._path(key).stat)
        except FileNotFoundError:
            return None
        return datetime.fromtimestamp(stat.st_mtime, UTC)

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    async def write(self, key: str, path: Path) -> None:
        target = self._path(key)

        def move() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(path, target)
            except OSError:
                # Staging on another filesystem: copy, then swap atomically.
                temporary = target.with_name(f".{target.name}.{uuid.uuid4()}")
                try:
                    with path.open("rb") as source, temporary.open("wb") as copy:
                        while chunk := source.read(CHUNK):
                            copy.write(chunk)
                    os.replace(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)

        await asyncio.to_thread(move)

    async def read(self, key: str) -> AsyncIterator[bytes]:
        path = self._path(key)
        try:
            handle = await asyncio.to_thread(path.open, "rb")
        except FileNotFoundError:
            raise BlobMissingError(key) from None
        try:
            while chunk := await asyncio.to_thread(handle.read, CHUNK):
                yield chunk
        finally:
            handle.close()

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)

    async def blobs(self, namespace: str) -> AsyncIterator[tuple[str, int]]:
        def scan() -> list[tuple[str, int]]:
            directory = self.root / namespace
            if not NAMESPACE.match(namespace) or not directory.is_dir():
                return []
            found = []
            for path in directory.glob("??/*"):
                key = f"{namespace}/{path.parent.name}/{path.name}"
                if is_blob_key(key) and path.is_file():
                    found.append((key, path.stat().st_size))
            return found

        for item in await asyncio.to_thread(scan):
            yield item

    async def namespaces(self) -> list[str]:
        def scan() -> list[str]:
            if not self.root.is_dir():
                return []
            return sorted(
                path.name
                for path in self.root.iterdir()
                if path.is_dir() and NAMESPACE.match(path.name)
            )

        return await asyncio.to_thread(scan)

    def describe(self) -> str:
        return str(self.root.resolve())

    async def check(self) -> None:
        def probe() -> None:
            self.root.mkdir(parents=True, exist_ok=True)
            if not os.access(self.root, os.W_OK):
                raise PermissionError(f"{self.root} is not writable")

        await asyncio.to_thread(probe)


@lru_cache
def get_store() -> BlobStore:
    settings = get_storage_settings()
    if settings.STORAGE_BACKEND == "s3":
        from app.core.storage.s3 import S3Store

        return S3Store.from_settings(settings)
    return LocalStore(settings.STORAGE_DIR)


@dataclass
class Staged:
    path: Path
    sha256: str
    size: int


def _staging_file() -> Path:
    directory = get_storage_settings().staging_dir
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{uuid.uuid4()}.part"


def _too_large() -> DomainError:
    return DomainError(status_code=413, detail="File is too large")


@asynccontextmanager
async def stage(source: IO[bytes], max_bytes: int) -> AsyncIterator[Staged]:
    """Copy an upload to a local temporary file while hashing it.

    The file is removed when the block exits unless `commit` moved it.
    """
    path = _staging_file()

    def copy() -> Staged:
        digest, size = hashlib.sha256(), 0
        with path.open("wb") as target:
            while chunk := source.read(CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise _too_large()
                digest.update(chunk)
                target.write(chunk)
        if size == 0:
            raise DomainError(status_code=422, detail="File is empty")
        return Staged(path=path, sha256=digest.hexdigest(), size=size)

    try:
        yield await asyncio.to_thread(copy)
    finally:
        path.unlink(missing_ok=True)


async def commit(namespace: str, staged: Staged) -> str:
    """Store content under its hash and renew old blobs' grace period; returns key."""
    store = get_store()
    key = blob_key(namespace, staged.sha256)
    async with MAINTENANCE_LOCK:
        modified = await store.modified_at(key)
        if (
            not await store.exists(key)
            or modified is None
            or modified <= get_datetime_utc() - BLOB_GRACE_PERIOD
        ):
            # Reusing an old orphan must renew its grace period before the
            # caller commits its database reference (e.g. camera captures).
            await store.write(key, staged.path)
    return key

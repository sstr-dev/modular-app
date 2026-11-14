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
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Literal

from pydantic import Field

from app.core.config import ModuleSettings
from app.core.exceptions import DomainError

CHUNK = 1024 * 1024
SHA256 = re.compile(r"^[0-9a-f]{64}$")
NAMESPACE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
# Namespaces whose blobs may be restored from backups.
NAMESPACES: set[str] = {"print-files"}


class StorageSettings(ModuleSettings):
    STORAGE_BACKEND: Literal["local"] = "local"
    # Root of the local backend; relative paths resolve against backend/.
    STORAGE_DIR: Path = Path("../data/storage")
    # Local directory for uploads being hashed before they are stored; must be
    # on the same filesystem as STORAGE_DIR for atomic moves (default inside it).
    STORAGE_STAGING_DIR: Path | None = None
    STORAGE_MAX_STAGED_BYTES: int = Field(default=16 * 1024**3, ge=1024)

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

    def local_path(self, key: str) -> Path | None:
        """Filesystem path for efficient serving; None for remote backends."""
        return None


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


@lru_cache
def get_store() -> BlobStore:
    settings = get_storage_settings()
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
async def stage(source: BinaryIO, max_bytes: int) -> AsyncIterator[Staged]:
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
    """Store staged content under its hash unless the blob exists; returns key."""
    store = get_store()
    key = blob_key(namespace, staged.sha256)
    if not await store.exists(key):
        await store.write(key, staged.path)
    return key

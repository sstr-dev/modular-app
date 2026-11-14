"""Storage state for the admin view: backend, usage per namespace, free space."""

import asyncio
import logging
import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.core.storage.base import get_storage_settings, get_store

logger = logging.getLogger(__name__)

# Listing stops after this many blobs; the totals are then lower bounds.
SCAN_LIMIT = 200_000


class NamespaceUsage(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    namespace: str
    blobs: int
    bytes: int


class Disk(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    path: str
    total_bytes: int
    free_bytes: int


class StorageStatus(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    backend: str
    location: str
    namespaces: list[NamespaceUsage]
    # True when SCAN_LIMIT was reached.
    truncated: bool
    max_staged_bytes: int
    # Filesystem of the local store (None for remote backends) and staging.
    storage_disk: Disk | None = None
    staging_disk: Disk | None = None
    # Set when the backend could not be reached or listed.
    error: str | None = None


def _disk(path: Path) -> Disk | None:
    # The directory may not exist yet: use the nearest existing parent.
    probe = path.resolve()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return Disk(
        path=str(path.resolve()), total_bytes=usage.total, free_bytes=usage.free
    )


async def storage_status() -> StorageStatus:
    settings = get_storage_settings()
    store = get_store()
    local = settings.STORAGE_BACKEND == "local"
    status = StorageStatus(
        backend=settings.STORAGE_BACKEND,
        location=store.describe(),
        namespaces=[],
        truncated=False,
        max_staged_bytes=settings.STORAGE_MAX_STAGED_BYTES,
        storage_disk=(
            await asyncio.to_thread(_disk, settings.STORAGE_DIR) if local else None
        ),
        staging_disk=await asyncio.to_thread(_disk, settings.staging_dir),
    )
    scanned = 0
    try:
        await store.check()
        for namespace in await store.namespaces():
            usage = NamespaceUsage(namespace=namespace, blobs=0, bytes=0)
            async for _key, size in store.blobs(namespace):
                usage.blobs += 1
                usage.bytes += size
                scanned += 1
                if scanned >= SCAN_LIMIT:
                    status.truncated = True
                    break
            status.namespaces.append(usage)
            if status.truncated:
                break
    except Exception as exc:  # shown in the admin view instead of failing
        logger.warning("Storage status failed: %s", exc)
        status.error = f"{type(exc).__name__}: {exc}"
    return status

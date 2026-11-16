"""Module-owned references and bounded, explicit storage maintenance."""

import hashlib
from collections.abc import Awaitable, Callable

from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.core.storage.base import (
    BLOB_GRACE_PERIOD,
    MAINTENANCE_LOCK,
    BlobMissingError,
    blob_key,
    get_store,
)
from app.core.storage.status import SCAN_LIMIT

ReferenceReader = Callable[[AsyncSession], Awaitable[set[str]]]
REFERENCES: dict[str, ReferenceReader] = {}
HASH_BYTE_LIMIT = 256 * 1024**2
CLEANUP_BATCH_SIZE = 500


class NamespaceIntegrity(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    namespace: str
    registered: bool = True
    references_checked: int = 0
    blobs_checked: int = 0
    missing: int = 0
    orphaned: int = 0
    orphaned_bytes: int = 0
    hashes_checked: int = 0
    corrupt: int = 0
    removed: int = 0
    removed_bytes: int = 0
    protected: int = 0


class StorageIntegrity(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    namespaces: list[NamespaceIntegrity]
    truncated: bool = False
    hash_truncated: bool = False
    error: str | None = None


async def inspect_storage(
    session: AsyncSession, *, verify_hashes: bool = False, cleanup: bool = False
) -> StorageIntegrity:
    """Unknown namespaces are reported but never considered orphaned.

    Re-read references in a fresh transaction before every cleanup batch. A missing
    timestamp protects the blob, as does a modification within the last hour.
    """
    report = StorageIntegrity(namespaces=[])
    try:
        await _inspect_storage(
            session, report, verify_hashes=verify_hashes, cleanup=cleanup
        )
    except OSError, BotoCoreError, ClientError:
        report.error = (
            "Storage could not be read or updated. Check the backend connection."
        )
    return report


async def _inspect_storage(
    session: AsyncSession,
    report: StorageIntegrity,
    *,
    verify_hashes: bool,
    cleanup: bool,
) -> None:
    store = get_store()
    remaining, hash_bytes = SCAN_LIMIT, 0
    for namespace in sorted(set(await store.namespaces()) | REFERENCES.keys()):
        reader = REFERENCES.get(namespace)
        item = NamespaceIntegrity(namespace=namespace, registered=reader is not None)
        report.namespaces.append(item)
        if reader is None:
            continue
        references = await reader(session)
        for sha256 in sorted(references):
            if remaining <= 0:
                report.truncated = True
                break
            remaining -= 1
            item.references_checked += 1
            if not await store.exists(blob_key(namespace, sha256)):
                item.missing += 1
        candidates: list[tuple[str, str, int]] = []
        async for key, size in store.blobs(namespace):
            if remaining <= 0:
                report.truncated = True
                break
            remaining -= 1
            item.blobs_checked += 1
            sha256 = key.rsplit("/", 1)[1]
            if sha256 not in references:
                item.orphaned += 1
                item.orphaned_bytes += size
                if cleanup:
                    candidates.append((key, sha256, size))
                    continue
            if verify_hashes:
                if hash_bytes + size > HASH_BYTE_LIMIT:
                    report.hash_truncated = True
                    continue
                digest = hashlib.sha256()
                try:
                    async for chunk in store.read(key):
                        hash_bytes += len(chunk)
                        if hash_bytes > HASH_BYTE_LIMIT:
                            report.hash_truncated = True
                            break
                        digest.update(chunk)
                    else:
                        item.hashes_checked += 1
                        item.corrupt += digest.hexdigest() != sha256
                except BlobMissingError:
                    # A concurrent deletion must not turn a report into a 404.
                    continue
        for start in range(0, len(candidates), CLEANUP_BATCH_SIZE):
            async with MAINTENANCE_LOCK:
                # End the read snapshot before checking current references.
                await session.rollback()
                current = await reader(session)
                for key, sha256, size in candidates[start : start + CLEANUP_BATCH_SIZE]:
                    modified = await store.modified_at(key)
                    if (
                        sha256 in current
                        or modified is None
                        or modified > get_datetime_utc() - BLOB_GRACE_PERIOD
                    ):
                        item.protected += 1
                    else:
                        await store.delete(key)
                        item.removed += 1
                        item.removed_bytes += size
        if report.truncated:
            break

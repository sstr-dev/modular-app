"""Copy blobs from a local storage directory into the configured backend.

Used to switch to S3: set the S3_* variables and STORAGE_BACKEND=s3, run

    uv run python -m app.core.storage.migrate [--source DIR] [--dry-run]

then restart the app. Blobs already present in the target are skipped, so the
command can be repeated (e.g. once more after stopping the app). Each file is
checked against its SHA-256 before upload; the source is never modified.
"""

import argparse
import asyncio
import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app.core.storage.base import (
    CHUNK,
    BlobStore,
    LocalStore,
    get_storage_settings,
    get_store,
)


@dataclass
class MigrationResult:
    copied: int = 0
    skipped: int = 0
    bytes: int = 0
    corrupt: list[str] = field(default_factory=list)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


async def migrate(
    source: LocalStore, target: BlobStore, dry_run: bool = False
) -> MigrationResult:
    result = MigrationResult()
    for namespace in await source.namespaces():
        async for key, size in source.blobs(namespace):
            if await target.exists(key):
                result.skipped += 1
                continue
            path = source.local_path(key)
            assert path is not None
            if await asyncio.to_thread(_sha256, path) != key.rsplit("/", 1)[1]:
                result.corrupt.append(key)
                continue
            if not dry_run:
                await target.write(key, path)
            result.copied += 1
            result.bytes += size
    return result


def _say(message: str, error: bool = False) -> None:
    (sys.stderr if error else sys.stdout).write(message + "\n")


def main(argv: list[str] | None = None) -> int:
    settings = get_storage_settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--source",
        type=Path,
        default=settings.STORAGE_DIR,
        help="local storage directory (default: STORAGE_DIR)",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    target = get_store()
    if settings.STORAGE_BACKEND == "local":
        _say("STORAGE_BACKEND is local; configure the target backend first.", True)
        return 2
    _say(f"Copying {args.source} → {target.describe()}")
    result = asyncio.run(migrate(LocalStore(args.source), target, args.dry_run))
    verb = "Would copy" if args.dry_run else "Copied"
    _say(
        f"{verb} {result.copied} blobs ({result.bytes} bytes), "
        f"{result.skipped} already present."
    )
    for key in result.corrupt:
        _say(f"Hash mismatch, not copied: {key}", True)
    return 1 if result.corrupt else 0


if __name__ == "__main__":
    raise SystemExit(main())

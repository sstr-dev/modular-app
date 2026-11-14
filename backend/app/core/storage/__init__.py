"""Content-addressed blob storage shared by modules (print files first).

Blobs are immutable and keyed by namespace and SHA-256:
`<namespace>/<first two hex digits>/<sha256>`. Identical uploads within a
namespace share one blob. The owning module tracks references in its own tables
and deletes a blob once no record uses the hash any more.

Uploads are staged in a local temporary file first: the hash is known only at
the end, and modules inspect staged content (e.g. G-code metadata) before
committing it. Backends implement `BlobStore`; `local` is built in and an
S3-compatible backend can be added behind the same interface. Callers must not
assume a filesystem path: `local_path` returns None for remote backends.

Namespaces are lowercase identifiers chosen by the owning module, e.g.
`print-files`; register new ones in `NAMESPACES` so backups can restore them.
"""

from app.core.storage.base import (
    NAMESPACES,
    BlobMissingError,
    BlobStore,
    Staged,
    blob_key,
    commit,
    get_store,
    stage,
)
from app.core.storage.responses import blob_response

__all__ = [
    "NAMESPACES",
    "BlobMissingError",
    "BlobStore",
    "Staged",
    "blob_key",
    "blob_response",
    "commit",
    "get_store",
    "stage",
]

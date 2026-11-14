import hashlib
import io

import pytest

from app.core import storage
from app.core.exceptions import DomainError

pytestmark = pytest.mark.anyio


async def test_stage_commit_read_delete(blob_storage):
    content = b"x" * (3 * 1024 * 1024 + 5)
    sha256 = hashlib.sha256(content).hexdigest()
    async with storage.stage(io.BytesIO(content), len(content)) as staged:
        assert (staged.sha256, staged.size) == (sha256, len(content))
        key = await storage.commit("print-files", staged)
    assert key == f"print-files/{sha256[:2]}/{sha256}"
    store = storage.get_store()
    assert store.local_path(key) == blob_storage / key
    assert b"".join([chunk async for chunk in store.read(key)]) == content
    # Committing identical content again keeps the existing blob.
    async with storage.stage(io.BytesIO(content), len(content)) as staged:
        assert await storage.commit("print-files", staged) == key
    await store.delete(key)
    assert not await store.exists(key)
    await store.delete(key)
    with pytest.raises(storage.BlobMissingError):
        async for _chunk in store.read(key):
            pass
    assert list((blob_storage / ".staging").iterdir()) == []


async def test_limits_and_key_validation(blob_storage):
    with pytest.raises(DomainError) as error:
        async with storage.stage(io.BytesIO(b"abc"), 2):
            pass
    assert error.value.status_code == 413
    with pytest.raises(DomainError) as error:
        async with storage.stage(io.BytesIO(b""), 2):
            pass
    assert error.value.status_code == 422
    assert list((blob_storage / ".staging").iterdir()) == []
    for namespace, sha256 in (("../etc", "a" * 64), ("print-files", "../x")):
        with pytest.raises(ValueError):
            storage.blob_key(namespace, sha256)
    with pytest.raises(ValueError):
        storage.get_store().local_path("../outside")

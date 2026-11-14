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


async def test_status_lists_namespaces(client, superuser_token_headers, blob_storage):
    content = b"status"
    async with storage.stage(io.BytesIO(content), 100) as staged:
        await storage.commit("print-files", staged)
    (blob_storage / "print-files" / "zz").mkdir()
    (blob_storage / "print-files" / "zz" / "junk").write_bytes(b"x")
    response = await client.get(
        "/api/v1/app-settings/storage", headers=superuser_token_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["backend"] == "local" and body["error"] is None
    assert body["namespaces"] == [
        {"namespace": "print-files", "blobs": 1, "bytes": len(content)}
    ]
    assert body["storage_disk"]["free_bytes"] > 0


async def test_s3_store_and_migration(blob_storage):
    from moto import mock_aws

    from app.core.storage.base import LocalStore, StorageSettings
    from app.core.storage.migrate import migrate
    from app.core.storage.s3 import S3Store

    content = b"s3 content" * 1000
    async with storage.stage(io.BytesIO(content), len(content)) as staged:
        key = await storage.commit("print-files", staged)
    with mock_aws():
        settings = StorageSettings(
            STORAGE_BACKEND="s3",
            S3_BUCKET="blobs",
            S3_REGION="us-east-1",
            S3_PREFIX="app",
            S3_ACCESS_KEY_ID="test",
            S3_SECRET_ACCESS_KEY="test",
        )
        assert settings.S3_PREFIX == "app/"
        target = S3Store.from_settings(settings)
        target.client.create_bucket(Bucket="blobs")
        await target.check()
        assert not await target.exists(key)

        result = await migrate(LocalStore(blob_storage), target, dry_run=True)
        assert (result.copied, await target.exists(key)) == (1, False)
        result = await migrate(LocalStore(blob_storage), target)
        assert (result.copied, result.bytes, result.corrupt) == (1, len(content), [])
        assert (await migrate(LocalStore(blob_storage), target)).skipped == 1
        # Stored under the prefix; listing strips it again.
        target.client.head_object(Bucket="blobs", Key=f"app/{key}")
        assert await target.namespaces() == ["print-files"]
        assert [item async for item in target.blobs("print-files")] == [
            (key, len(content))
        ]
        assert b"".join([chunk async for chunk in target.read(key)]) == content

        await target.delete(key)
        assert not await target.exists(key)
        with pytest.raises(storage.BlobMissingError):
            async for _chunk in target.read(key):
                pass


def test_s3_settings_validation():
    from pydantic import ValidationError

    from app.core.storage.base import StorageSettings

    with pytest.raises(ValidationError):
        StorageSettings(STORAGE_BACKEND="s3")
    with pytest.raises(ValidationError):
        StorageSettings(STORAGE_BACKEND="s3", S3_BUCKET="b", S3_ACCESS_KEY_ID="k")

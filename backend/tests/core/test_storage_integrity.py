import hashlib
import os
from datetime import timedelta

import pytest
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.core.storage import blob_key, integrity
from app.modules.audit.models import AuditLog
from app.modules.printers.models import PrintFile

pytestmark = pytest.mark.anyio
BASE = "/api/v1/app-settings/storage/integrity"


def print_files(report):
    """The print-files entry; other modules register namespaces too."""
    return next(item for item in report.namespaces if item.namespace == "print-files")


def put_blob(root, content, *, old=True, namespace="print-files", sha256=None):
    sha256 = sha256 or hashlib.sha256(content).hexdigest()
    path = root / blob_key(namespace, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if old:
        timestamp = (get_datetime_utc() - timedelta(hours=2)).timestamp()
        os.utime(path, (timestamp, timestamp))
    return path, sha256


async def test_report_cleanup_and_permissions(
    client, db, superuser_token_headers, normal_user_token_headers, blob_storage
):
    kept, kept_sha = put_blob(blob_storage, b"kept")
    orphan, _ = put_blob(blob_storage, b"orphan")
    young, _ = put_blob(blob_storage, b"young", old=False)
    corrupt, bad_sha = put_blob(blob_storage, b"bad", sha256="b" * 64)
    unknown, _ = put_blob(blob_storage, b"unknown", namespace="unknown")
    media, _ = put_blob(blob_storage, b"old camera", namespace="print-media")
    for sha in (kept_sha, bad_sha, "c" * 64, kept_sha):
        db.add(PrintFile(filename="part.gcode", size=4, sha256=sha))
    await db.commit()
    for method, path in ((client.get, BASE), (client.post, BASE + "/cleanup")):
        assert (
            await method(path, headers=normal_user_token_headers)
        ).status_code == 403
    headers = superuser_token_headers
    plain = (await client.get(BASE, headers=headers)).json()
    assert all(item["hashes_checked"] == 0 for item in plain["namespaces"])
    report = (
        await client.get(BASE, headers=headers, params={"verify_hashes": True})
    ).json()
    files = next(
        item for item in report["namespaces"] if item["namespace"] == "print-files"
    )
    assert files["references_checked"] == 3
    assert (
        files["missing"],
        files["orphaned"],
        files["orphaned_bytes"],
        files["corrupt"],
    ) == (1, 2, 11, 1)
    result = await client.post(BASE + "/cleanup", headers=headers)
    assert result.status_code == 200, result.text
    assert sum(item["removed"] for item in result.json()["namespaces"]) == 2
    assert all(path.exists() for path in (kept, young, corrupt, unknown))
    assert not orphan.exists() and not media.exists()
    audit = (
        await db.exec(
            select(AuditLog).where(AuditLog.action == "storage.orphans_removed")
        )
    ).one()
    assert audit.message == "Removed 2 orphaned blobs (16 bytes)"
    assert (await client.post(BASE + "/cleanup", headers=headers)).status_code == 200


async def test_recheck_protects_new_reference(db, blob_storage, monkeypatch):
    path, sha = put_blob(blob_storage, b"new reference")
    calls = 0

    async def references(session):
        nonlocal calls
        calls += 1
        if calls == 2:
            session.add(PrintFile(filename="new.gcode", size=13, sha256=sha))
            await session.commit()
        return set((await session.exec(select(PrintFile.sha256))).all())

    monkeypatch.setitem(integrity.REFERENCES, "print-files", references)
    report = await integrity.inspect_storage(db, cleanup=True)
    assert calls == 2 and path.exists()
    assert print_files(report).protected == 1


async def test_limits_and_unknown_timestamp(db, blob_storage, monkeypatch):
    from app.core.storage.base import LocalStore

    path, _ = put_blob(blob_storage, b"orphan")
    monkeypatch.setattr(integrity, "HASH_BYTE_LIMIT", 1)
    report = await integrity.inspect_storage(db, verify_hashes=True)
    assert report.hash_truncated and print_files(report).hashes_checked == 0
    monkeypatch.setattr(integrity, "SCAN_LIMIT", 0)
    assert (await integrity.inspect_storage(db)).truncated
    monkeypatch.setattr(integrity, "SCAN_LIMIT", 100)

    async def unknown_timestamp(_self, _key):
        return None

    monkeypatch.setattr(LocalStore, "modified_at", unknown_timestamp)
    report = await integrity.inspect_storage(db, cleanup=True)
    assert print_files(report).protected == 1 and path.exists()


async def test_reused_orphan_gets_new_grace_period(db, blob_storage):
    import io

    from app.core import storage

    path, sha = put_blob(blob_storage, b"reused")
    async with storage.stage(io.BytesIO(b"reused"), 100) as staged:
        await storage.commit("print-files", staged)
    assert path.exists()
    report = await integrity.inspect_storage(db, cleanup=True)
    assert print_files(report).protected == 1
    assert await storage.get_store().exists(blob_key("print-files", sha))


async def test_media_references_survive_cleanup(db, blob_storage):
    from app.modules.printers.models import Printer, PrintJob, PrintMedia

    path, sha = put_blob(blob_storage, b"camera", namespace="print-media")
    printer = Printer(name="Camera", provider="moonraker")
    db.add(printer)
    await db.flush()
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state="completed",
        started_at=now,
        last_observed_at=now,
    )
    db.add(job)
    await db.flush()
    db.add(
        PrintMedia(
            job_id=job.id,
            camera_id="one",
            camera_name="Camera",
            kind="snapshot",
            media_type="image/jpeg",
            sha256=sha,
            size=6,
        )
    )
    await db.commit()
    report = await integrity.inspect_storage(db, cleanup=True)
    media = next(item for item in report.namespaces if item.namespace == "print-media")
    assert media.references_checked == 1 and media.orphaned == 0 and path.exists()
    # Printer cascades leave contents behind, which explicit cleanup can collect.
    await db.delete(await db.get(Printer, printer.id))
    await db.commit()
    report = await integrity.inspect_storage(db, cleanup=True)
    assert sum(item.removed for item in report.namespaces) == 1
    assert not path.exists()


async def test_partial_cleanup_failure_is_audited(
    client, db, superuser_token_headers, blob_storage, monkeypatch
):
    from app.core.storage.base import LocalStore

    put_blob(blob_storage, b"one")
    put_blob(blob_storage, b"two")
    original_delete = LocalStore.delete
    calls = 0

    async def fail_second(store, key):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("private backend details")
        await original_delete(store, key)

    monkeypatch.setattr(LocalStore, "delete", fail_second)
    response = await client.post(BASE + "/cleanup", headers=superuser_token_headers)
    assert response.status_code == 200
    assert response.json()["error"] and "private" not in response.text
    assert sum(item["removed"] for item in response.json()["namespaces"]) == 1
    audit = (
        await db.exec(
            select(AuditLog).where(AuditLog.action == "storage.orphans_removed")
        )
    ).one()
    assert audit.message == "Removed 1 orphaned blobs (3 bytes)"


async def test_s3_modification_time_and_grace_period(db, tmp_path, monkeypatch):
    from moto import mock_aws

    from app.core.storage.base import StorageSettings
    from app.core.storage.s3 import S3Store

    with mock_aws():
        store = S3Store.from_settings(
            StorageSettings(
                _env_file=None,
                STORAGE_BACKEND="s3",
                S3_BUCKET="integrity-test",
                S3_REGION="us-east-1",
                S3_ACCESS_KEY_ID="test",
                S3_SECRET_ACCESS_KEY="test",
            )
        )
        store.client.create_bucket(Bucket="integrity-test")
        content = b"recent s3 object"
        key = blob_key("print-files", hashlib.sha256(content).hexdigest())
        assert await store.modified_at(key) is None
        path = tmp_path / "upload"
        path.write_bytes(content)
        await store.write(key, path)
        assert await store.modified_at(key) is not None
        monkeypatch.setattr(integrity, "get_store", lambda: store)
        report = await integrity.inspect_storage(db, cleanup=True)
        assert print_files(report).protected == 1 and await store.exists(key)


async def test_upload_and_cleanup_are_serialized(db, blob_storage, monkeypatch):
    import asyncio
    import io

    from app.core import storage
    from app.core.storage.base import LocalStore

    path, _ = put_blob(blob_storage, b"concurrent reuse")
    writing, release = asyncio.Event(), asyncio.Event()
    original_write = LocalStore.write

    async def paused_write(store, key, source):
        writing.set()
        await release.wait()
        await original_write(store, key, source)

    monkeypatch.setattr(LocalStore, "write", paused_write)
    async with storage.stage(io.BytesIO(b"concurrent reuse"), 100) as staged:
        upload = asyncio.create_task(storage.commit("print-files", staged))
        await writing.wait()
        cleanup = asyncio.create_task(integrity.inspect_storage(db, cleanup=True))
        await asyncio.sleep(0)
        assert not cleanup.done()
        release.set()
        await upload
        report = await cleanup
    assert path.exists() and print_files(report).protected == 1


async def test_cleanup_reads_references_once_per_batch(db, blob_storage, monkeypatch):
    from app.core.storage.base import MAINTENANCE_LOCK

    paths = [put_blob(blob_storage, str(i).encode())[0] for i in range(1001)]
    young, _ = put_blob(blob_storage, b"young", old=False)
    calls = 0

    async def references(session):
        nonlocal calls
        calls += 1
        if calls > 1:
            assert MAINTENANCE_LOCK.locked()
            assert not session.in_transaction()
        return set((await session.exec(select(PrintFile.sha256))).all())

    monkeypatch.setitem(integrity.REFERENCES, "print-files", references)
    report = await integrity.inspect_storage(db, cleanup=True)
    files = next(item for item in report.namespaces if item.namespace == "print-files")
    assert calls == 4  # Initial scan and three batches of at most 500 candidates.
    assert (files.orphaned, files.removed, files.protected) == (1002, 1001, 1)
    assert files.removed_bytes == sum(len(str(i)) for i in range(1001))
    assert young.exists() and not any(path.exists() for path in paths)


async def test_hash_check_continues_after_blob_vanishes(db, blob_storage, monkeypatch):
    from app.core.storage.base import BlobMissingError, LocalStore

    put_blob(blob_storage, b"first")
    put_blob(blob_storage, b"second")
    put_blob(blob_storage, b"media", namespace="print-media", sha256="b" * 64)
    original_read = LocalStore.read
    calls = 0

    async def vanish_first(store, key):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise BlobMissingError(key)
        async for chunk in original_read(store, key):
            yield chunk

    monkeypatch.setattr(LocalStore, "read", vanish_first)
    report = await integrity.inspect_storage(db, verify_hashes=True)
    by_name = {item.namespace: item for item in report.namespaces}
    files, media = by_name["print-files"], by_name["print-media"]
    assert calls == 3
    assert files.hashes_checked == 1
    assert media.hashes_checked == 1 and media.corrupt == 1
    assert not report.truncated and not report.hash_truncated

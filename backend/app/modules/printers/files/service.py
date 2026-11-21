"""Print file library, metadata and signed agent download links.

Contents live in the blob store (`app.core.storage`, namespace `print-files`)
under their SHA-256; identical uploads share one blob.
"""

import asyncio
import base64
import hashlib
import hmac
import time
import uuid
from pathlib import Path
from typing import Any, BinaryIO

from sqlmodel import col, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import storage
from app.core.config import get_app_settings
from app.core.database import SessionFactory, commit
from app.core.exceptions import DomainError
from app.modules.auth.config import get_settings as get_auth_settings
from app.modules.printers import control, printer_log, service
from app.modules.printers.config import get_settings
from app.modules.printers.files.gcode import parse_file
from app.modules.printers.models import PrintFile
from app.modules.printers.schemas import PrintFileUpdate

NAMESPACE = "print-files"
EXTENSIONS = (".gcode", ".bgcode")
# Providers whose agent driver accepts binary G-code.
BGCODE_PROVIDERS = frozenset({"prusalink"})
DOWNLOAD_TOKEN_SECONDS = 15 * 60


def blob_key(item: PrintFile) -> str:
    return storage.blob_key(NAMESPACE, item.sha256)


async def referenced(session: AsyncSession, sha256: str) -> bool:
    return (
        await session.exec(
            select(func.count())
            .select_from(PrintFile)
            .where(PrintFile.sha256 == sha256)
        )
    ).one() > 0


async def release(session: AsyncSession, sha256: str) -> None:
    """Delete the content once no print file uses it (identical uploads share it)."""
    if not await referenced(session, sha256):
        await storage.get_store().delete(storage.blob_key(NAMESPACE, sha256))


async def migrate_legacy_files(session: AsyncSession) -> int:
    """Move files from PRINT_FILES_DIR/<id>.gcode (before blob storage) into the store.

    Idempotent; runs at startup. Returns the number of moved files.
    """
    legacy = get_settings().PRINT_FILES_DIR
    if not await asyncio.to_thread(legacy.is_dir):
        return 0
    store, moved = storage.get_store(), 0
    for item in (await session.exec(select(PrintFile))).all():
        path = legacy / f"{item.id}.gcode"
        if not await asyncio.to_thread(path.is_file):
            continue
        key = blob_key(item)
        if await store.exists(key):
            await asyncio.to_thread(path.unlink)
        else:
            await store.write(key, path)
        moved += 1
    return moved


def safe_filename(name: str | None) -> str:
    name = Path(name or "").name.strip()
    if not name.lower().endswith(EXTENSIONS):
        raise DomainError(
            status_code=422, detail="Only .gcode and .bgcode files are supported"
        )
    if len(name) > 255 or any(ord(char) < 32 for char in name):
        raise DomainError(status_code=422, detail="Invalid file name")
    return name


async def create_file(
    session: AsyncSession, name: str | None, source: BinaryIO, actor: str | None
) -> PrintFile:
    """Store an upload; identical content is kept once.

    The record is committed before the blob, so a concurrent delete of another
    record with the same content never removes the blob from under it.
    """
    filename = safe_filename(name)
    async with storage.stage(source, get_settings().PRINT_FILE_MAX_BYTES) as staged:
        metadata = (
            await asyncio.to_thread(parse_file, staged.path, filename)
        ).as_dict()
        parts = metadata.pop("parts_per_plate") or 1
        item = PrintFile(
            filename=filename,
            size=staged.size,
            sha256=staged.sha256,
            parts_per_plate=parts,
            uploaded_by=actor,
            **metadata,
        )
        session.add(item)
        await commit(session)
        try:
            await storage.commit(NAMESPACE, staged)
        except BaseException:
            await session.delete(item)
            await commit(session)
            raise
    await session.refresh(item)
    return item


async def get_file(session: AsyncSession, file_id: uuid.UUID) -> PrintFile:
    item = await session.get(PrintFile, file_id)
    if item is None:
        raise DomainError(status_code=404, detail="Print file not found")
    return item


async def list_files(
    session: AsyncSession, skip: int, limit: int, search: str | None
) -> dict[str, Any]:
    query = select(PrintFile)
    if search:
        pattern = f"%{search.lower()}%"
        query = query.where(
            or_(
                func.lower(PrintFile.filename).like(pattern),
                func.lower(col(PrintFile.printer_model)).like(pattern),
                func.lower(col(PrintFile.filament_type)).like(pattern),
            )
        )
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (
        await session.exec(
            query.order_by(col(PrintFile.uploaded_at).desc(), col(PrintFile.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": rows, "count": count}


async def update_file(
    session: AsyncSession, file_id: uuid.UUID, body: PrintFileUpdate
) -> PrintFile:
    item = await get_file(session, file_id)
    for name, value in body.model_dump(exclude_unset=True).items():
        if name == "parts_per_plate" and value is None:
            continue
        if name == "notes":
            value = value or ""
        elif isinstance(value, str):
            value = value.strip() or None
        setattr(item, name, value)
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def delete_file(session: AsyncSession, file_id: uuid.UUID) -> None:
    item = await get_file(session, file_id)
    sha256 = item.sha256
    await session.delete(item)
    await commit(session)
    await release(session, sha256)


# Signed downloads -------------------------------------------------------------


def _signature(payload: str) -> str:
    key = get_auth_settings().SECRET_KEY.get_secret_value().encode()
    digest = hmac.new(key, b"print-file:" + payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def download_token(file_id: uuid.UUID, now: float | None = None) -> str:
    expires = int((now or time.time()) + DOWNLOAD_TOKEN_SECONDS)
    payload = f"{file_id}.{expires}"
    return f"{expires}.{_signature(payload)}"


def verify_token(file_id: uuid.UUID, token: str, now: float | None = None) -> bool:
    try:
        expires, signature = token.split(".", 1)
        expiry = int(expires)
    except ValueError:
        return False
    if expiry < (now or time.time()):
        return False
    return hmac.compare_digest(signature, _signature(f"{file_id}.{expiry}"))


def download_url(base_url: str, item: PrintFile) -> str:
    base = get_settings().PRINT_FILES_PUBLIC_URL or base_url.rstrip("/")
    prefix = get_app_settings().API_V1_STR
    return (
        f"{base}{prefix}/print-files/{item.id}/content?token={download_token(item.id)}"
    )


async def send_file(
    factory: SessionFactory,
    printer_id: uuid.UUID,
    file_id: uuid.UUID,
    start: bool,
    base_url: str,
    actor: str | None,
) -> None:
    """Have the printer's agent download the file and upload it to the printer."""
    async with factory() as session:
        item = await get_file(session, file_id)
        printer = await service.get_printer(session, printer_id)
        if (
            item.filename.lower().endswith(".bgcode")
            and printer.provider not in BGCODE_PROVIDERS
        ):
            raise DomainError(
                status_code=422,
                detail="Binary G-code (.bgcode) can only be sent to PrusaLink printers",
            )
        url = download_url(base_url, item)
        payload = {
            "url": url,
            "sha256": item.sha256,
            "filename": item.filename,
            "start": start,
        }
    await control.run_command(
        factory,
        printer_id,
        "print_file",
        payload,
        "sending print files",
        "Agent could not send the file; check the printer connection, storage and download URL",
        timeout=get_settings().PRINT_SEND_TIMEOUT_SECONDS,
    )
    async with factory() as session:
        await printer_log.record_operation(
            session,
            await service.get_printer(session, printer_id),
            "command",
            actor,
            f"{'print' if start else 'upload'} {item.filename}",
        )

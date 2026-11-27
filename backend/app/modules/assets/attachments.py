"""Images and documents of assets and models.

Files live in the shared blob store (`asset-images`, `asset-documents`),
content-addressed: identical uploads share one blob, which is removed once no
row refers to its hash. The browser downsizes photos, strips EXIF data and
renders a thumbnail before uploading (no image library on the server); the
server checks the image signature and sizes.

An asset also shows the images and documents of its model (`inherited`).
"""

import contextlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import IO, Any
from urllib.parse import quote, urlsplit

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.responses import Response

from app.core import storage
from app.core.database import commit
from app.core.exceptions import DomainError
from app.integrations.paperless import Paperless
from app.integrations.paperless import client as paperless_client
from app.modules.assets.config import get_settings
from app.modules.assets.models import (
    Asset,
    AssetDocument,
    AssetDocumentLink,
    AssetImage,
    AssetModel,
    Company,
    ConsumableItem,
    Contract,
    Service,
    SoftwareLicense,
)
from app.modules.assets.schemas import (
    AttachmentTarget,
    DocumentType,
    DocumentUpdate,
    ImageTarget,
    ImageUpdate,
    PaperlessAttach,
)
from app.modules.users.models import User

IMAGES = "asset-images"
DOCUMENTS = "asset-documents"
THUMBNAIL_MAX_BYTES = 1024 * 1024
LOGO_MAX_BYTES = 1024 * 1024
# Stored media types of documents; anything else is served as binary data.
DOCUMENT_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "text/plain",
    "text/csv",
    "application/zip",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.spreadsheet",
}


# Targets


TARGETS: dict[str, tuple[type[Any], str, str]] = {
    # target: (model, label, column in asset_image / asset_document_link)
    "asset": (Asset, "Asset", "asset_id"),
    "model": (AssetModel, "Model", "model_id"),
    "license": (SoftwareLicense, "License", "license_id"),
    "contract": (Contract, "Contract", "contract_id"),
    "consumable": (ConsumableItem, "Consumable", "consumable_item_id"),
    "service": (Service, "Service", "service_id"),
}


async def _check_target(
    session: AsyncSession, target: AttachmentTarget, target_id: uuid.UUID
) -> Any:
    model, label, _ = TARGETS[target]
    item = await session.get(model, target_id)
    if item is None:
        raise DomainError(status_code=404, detail=f"{label} not found")
    return item


def _target_values(target: AttachmentTarget, target_id: uuid.UUID) -> dict[str, Any]:
    return {TARGETS[target][2]: target_id}


def _link_column(target: AttachmentTarget) -> Any:
    return col(getattr(AssetDocumentLink, TARGETS[target][2]))


def _image_column(target: ImageTarget) -> Any:
    return col(AssetImage.asset_id if target == "asset" else AssetImage.model_id)


def _clean_name(filename: str | None, fallback: str) -> str:
    name = Path(filename or "").name.strip()
    return (name or fallback)[:255]


# Blob references


async def _release(session: AsyncSession, namespace: str, hashes: set[str]) -> None:
    """Delete blobs no row refers to any more (after the commit)."""
    store = storage.get_store()
    for sha256 in hashes:
        if namespace == IMAGES:
            statement = (
                select(func.count())
                .select_from(AssetImage)
                .where(
                    (col(AssetImage.sha256) == sha256)
                    | (col(AssetImage.thumbnail_sha256) == sha256)
                )
            )
        else:
            statement = (
                select(func.count())
                .select_from(AssetDocument)
                .where(col(AssetDocument.sha256) == sha256)
            )
        used = (await session.exec(statement)).one()
        if namespace == IMAGES:
            used += (
                await session.exec(
                    select(func.count())
                    .select_from(Company)
                    .where(col(Company.logo_sha256) == sha256)
                )
            ).one()
        if not used:
            await store.delete(storage.blob_key(namespace, sha256))


async def release_images(session: AsyncSession, hashes: set[str]) -> None:
    """Remove image blobs (photos, thumbnails, logos) nothing uses any more."""
    await _release(session, IMAGES, hashes)


@dataclass
class Orphans:
    """What deleting an asset or model leaves behind (collected beforehand)."""

    image_hashes: set[str] = field(default_factory=set)
    document_ids: set[uuid.UUID] = field(default_factory=set)


async def collect_orphans(
    session: AsyncSession, target: AttachmentTarget, target_id: uuid.UUID
) -> Orphans:
    images: list[AssetImage] = []
    if target in ("asset", "model"):
        image_column = _image_column(target)
        images = list(
            (
                await session.exec(select(AssetImage).where(image_column == target_id))
            ).all()
        )
    link_column = _link_column(target)
    documents = (
        await session.exec(
            select(AssetDocumentLink.document_id).where(link_column == target_id)
        )
    ).all()
    hashes = {image.sha256 for image in images}
    hashes |= {image.thumbnail_sha256 for image in images if image.thumbnail_sha256}
    return Orphans(image_hashes=hashes, document_ids=set(documents))


async def purge_orphans(session: AsyncSession, orphans: Orphans) -> None:
    """After the target was deleted: drop unlinked documents and unused blobs."""
    document_hashes: set[str] = set()
    for document_id in orphans.document_ids:
        links = (
            await session.exec(
                select(func.count())
                .select_from(AssetDocumentLink)
                .where(col(AssetDocumentLink.document_id) == document_id)
            )
        ).one()
        document = await session.get(AssetDocument, document_id)
        if document and not links:
            if document.sha256:
                document_hashes.add(document.sha256)
            await session.delete(document)
    await commit(session)
    await _release(session, IMAGES, orphans.image_hashes)
    await _release(session, DOCUMENTS, document_hashes)


# Images


def _sniff_image(path: Path) -> str | None:
    with path.open("rb") as handle:
        head = handle.read(12)
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _image_public(image: AssetImage, inherited: bool = False) -> dict[str, Any]:
    return {
        **image.model_dump(),
        "has_thumbnail": image.thumbnail_sha256 is not None,
        "inherited": inherited,
    }


def _image_order() -> tuple[Any, ...]:
    return (
        col(AssetImage.is_primary).desc(),
        col(AssetImage.sort_order),
        col(AssetImage.created_at),
    )


async def list_images(
    session: AsyncSession, target: ImageTarget, target_id: uuid.UUID
) -> dict[str, Any]:
    item = await _check_target(session, target, target_id)
    column = _image_column(target)
    own = (
        await session.exec(
            select(AssetImage).where(column == target_id).order_by(*_image_order())
        )
    ).all()
    data = [_image_public(image) for image in own]
    if isinstance(item, Asset) and item.model_id:
        inherited = (
            await session.exec(
                select(AssetImage)
                .where(col(AssetImage.model_id) == item.model_id)
                .order_by(*_image_order())
            )
        ).all()
        data += [_image_public(image, inherited=True) for image in inherited]
    return {"data": data}


async def add_image(
    session: AsyncSession,
    target: ImageTarget,
    target_id: uuid.UUID,
    *,
    source: IO[bytes],
    filename: str | None,
    thumbnail: IO[bytes] | None,
    caption: str | None,
    width: int | None,
    height: int | None,
    actor: User,
) -> dict[str, Any]:
    await _check_target(session, target, target_id)
    async with contextlib.AsyncExitStack() as stack:
        staged = await stack.enter_async_context(
            storage.stage(source, get_settings().ASSET_IMAGE_MAX_BYTES)
        )
        content_type = _sniff_image(staged.path)
        if content_type is None:
            raise DomainError(status_code=422, detail="Only JPEG, PNG and WebP images")
        thumb = None
        if thumbnail is not None:
            thumb = await stack.enter_async_context(
                storage.stage(thumbnail, THUMBNAIL_MAX_BYTES)
            )
            if _sniff_image(thumb.path) is None:
                raise DomainError(
                    status_code=422, detail="Thumbnail must be JPEG, PNG or WebP"
                )
        column = _image_column(target)
        existing = (
            await session.exec(
                select(func.count()).select_from(AssetImage).where(column == target_id)
            )
        ).one()
        image = AssetImage(
            **_target_values(target, target_id),
            sha256=staged.sha256,
            thumbnail_sha256=thumb.sha256 if thumb else None,
            filename=_clean_name(filename, "image"),
            content_type=content_type,
            size_bytes=staged.size,
            width=width,
            height=height,
            caption=caption,
            is_primary=existing == 0,
            sort_order=existing,
            uploaded_by_id=actor.id,
        )
        session.add(image)
        await commit(session)
        try:
            await storage.commit(IMAGES, staged)
            if thumb:
                await storage.commit(IMAGES, thumb)
        except BaseException:
            await session.delete(image)
            await commit(session)
            raise
    await session.refresh(image)
    return _image_public(image)


async def _get_image(session: AsyncSession, image_id: uuid.UUID) -> AssetImage:
    image = await session.get(AssetImage, image_id)
    if image is None:
        raise DomainError(status_code=404, detail="Image not found")
    return image


async def update_image(
    session: AsyncSession, image_id: uuid.UUID, body: ImageUpdate
) -> dict[str, Any]:
    image = await _get_image(session, image_id)
    if body.is_primary and not image.is_primary:
        column = col(AssetImage.asset_id if image.asset_id else AssetImage.model_id)
        others = (
            await session.exec(
                select(AssetImage).where(
                    column == (image.asset_id or image.model_id),
                    col(AssetImage.is_primary).is_(True),
                )
            )
        ).all()
        for other in others:
            other.is_primary = False
    image.caption = body.caption
    image.is_primary = body.is_primary
    image.sort_order = body.sort_order
    await commit(session)
    await session.refresh(image)
    return _image_public(image)


async def delete_image(session: AsyncSession, image_id: uuid.UUID) -> None:
    image = await _get_image(session, image_id)
    hashes = {image.sha256} | (
        {image.thumbnail_sha256} if image.thumbnail_sha256 else set()
    )
    await session.delete(image)
    await commit(session)
    await _release(session, IMAGES, hashes)


async def image_content(
    session: AsyncSession, image_id: uuid.UUID, thumbnail: bool
) -> Response:
    image = await _get_image(session, image_id)
    sha256 = (thumbnail and image.thumbnail_sha256) or image.sha256
    return await storage.blob_response(
        storage.blob_key(IMAGES, sha256), image.filename, image.content_type
    )


# Company logos


async def _company(session: AsyncSession, company_id: uuid.UUID) -> Company:
    company = await session.get(Company, company_id)
    if company is None:
        raise DomainError(status_code=404, detail="Company not found")
    return company


async def set_logo(
    session: AsyncSession, company_id: uuid.UUID, source: IO[bytes]
) -> Company:
    """Store a logo (the browser sends a small WebP); replaces the old one."""
    company = await _company(session, company_id)
    previous = company.logo_sha256
    async with storage.stage(source, LOGO_MAX_BYTES) as staged:
        content_type = _sniff_image(staged.path)
        if content_type is None:
            raise DomainError(status_code=422, detail="Only JPEG, PNG and WebP images")
        await storage.commit(IMAGES, staged)
        company.logo_sha256 = staged.sha256
        company.logo_content_type = content_type
        await commit(session)
    if previous and previous != company.logo_sha256:
        await _release(session, IMAGES, {previous})
    await session.refresh(company)
    return company


async def delete_logo(session: AsyncSession, company_id: uuid.UUID) -> Company:
    company = await _company(session, company_id)
    previous = company.logo_sha256
    company.logo_sha256 = None
    company.logo_content_type = None
    await commit(session)
    if previous:
        await _release(session, IMAGES, {previous})
    await session.refresh(company)
    return company


async def logo_content(session: AsyncSession, company_id: uuid.UUID) -> Response:
    company = await _company(session, company_id)
    if not company.logo_sha256:
        raise DomainError(status_code=404, detail="Company has no logo")
    return await storage.blob_response(
        storage.blob_key(IMAGES, company.logo_sha256),
        f"logo-{company.id}",
        company.logo_content_type or "image/webp",
    )


# Documents


def _document_public(
    document: AssetDocument, link_count: int = 1, inherited: bool = False
) -> dict[str, Any]:
    return {**document.model_dump(), "link_count": link_count, "inherited": inherited}


def _link_counts() -> Any:
    return (
        select(AssetDocumentLink.document_id, func.count().label("links"))
        .group_by(col(AssetDocumentLink.document_id))
        .subquery()
    )


async def list_documents(
    session: AsyncSession, q: str | None, skip: int, limit: int
) -> dict[str, Any]:
    """All documents (to attach an existing one), newest first."""
    counts = _link_counts()
    conditions = []
    if q:
        pattern = f"%{q.strip().lower()}%"
        conditions.append(
            func.lower(AssetDocument.title).like(pattern)
            | func.lower(func.coalesce(AssetDocument.filename, "")).like(pattern)
        )
    total = (
        await session.exec(
            select(func.count()).select_from(AssetDocument).where(*conditions)
        )
    ).one()
    rows = (
        await session.exec(
            select(AssetDocument, func.coalesce(counts.c.links, 0))
            .outerjoin(counts, counts.c.document_id == AssetDocument.id)
            .where(*conditions)
            .order_by(col(AssetDocument.created_at).desc(), col(AssetDocument.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {
        "data": [_document_public(document, links) for document, links in rows],
        "count": total,
    }


async def _documents_of(
    session: AsyncSession, column: Any, target_id: uuid.UUID, inherited: bool
) -> list[dict[str, Any]]:
    counts = _link_counts()
    rows = (
        await session.exec(
            select(AssetDocument, func.coalesce(counts.c.links, 0))
            .join(
                AssetDocumentLink,
                col(AssetDocumentLink.document_id) == AssetDocument.id,
            )
            .outerjoin(counts, counts.c.document_id == AssetDocument.id)
            .where(column == target_id)
            .order_by(
                col(AssetDocument.document_date).desc(),
                col(AssetDocument.created_at).desc(),
            )
        )
    ).all()
    return [_document_public(document, links, inherited) for document, links in rows]


async def target_documents(
    session: AsyncSession, target: AttachmentTarget, target_id: uuid.UUID
) -> dict[str, Any]:
    item = await _check_target(session, target, target_id)
    column = _link_column(target)
    data = await _documents_of(session, column, target_id, inherited=False)
    if isinstance(item, Asset) and item.model_id:
        data += await _documents_of(
            session, col(AssetDocumentLink.model_id), item.model_id, inherited=True
        )
    return {"data": data, "count": len(data)}


def _check_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    if len(url) > 1024 or parts.scheme not in ("http", "https") or not parts.netloc:
        raise DomainError(status_code=422, detail="Enter an http(s) link")
    return url


async def add_document(
    session: AsyncSession,
    target: AttachmentTarget,
    target_id: uuid.UUID,
    *,
    source: IO[bytes] | None,
    filename: str | None,
    content_type: str | None,
    url: str | None,
    title: str | None,
    document_type: DocumentType | None,
    document_date: date | None,
    actor: User,
) -> dict[str, Any]:
    await _check_target(session, target, target_id)
    if (source is None) == (not url):
        raise DomainError(status_code=422, detail="Upload a file or enter a link")
    values: dict[str, Any] = {
        "document_type": document_type,
        "document_date": document_date,
        "uploaded_by_id": actor.id,
    }
    if source is None:
        assert url is not None
        link = _check_url(url)
        document = AssetDocument(
            storage="link", url=link, title=(title or link)[:255], **values
        )
        session.add(document)
        await session.flush()
        session.add(
            AssetDocumentLink(
                document_id=document.id, **_target_values(target, target_id)
            )
        )
        await commit(session)
        await session.refresh(document)
        return _document_public(document)
    name = _clean_name(filename, "document")
    async with storage.stage(source, get_settings().ASSET_DOCUMENT_MAX_BYTES) as staged:
        document = AssetDocument(
            storage="local",
            sha256=staged.sha256,
            filename=name,
            content_type=(
                content_type
                if content_type in DOCUMENT_TYPES
                else "application/octet-stream"
            ),
            size_bytes=staged.size,
            title=(title or name)[:255],
            **values,
        )
        session.add(document)
        await session.flush()
        session.add(
            AssetDocumentLink(
                document_id=document.id, **_target_values(target, target_id)
            )
        )
        await commit(session)
        try:
            await storage.commit(DOCUMENTS, staged)
        except BaseException:
            await session.delete(document)
            await commit(session)
            raise
    await session.refresh(document)
    return _document_public(document)


async def _get_document(session: AsyncSession, document_id: uuid.UUID) -> AssetDocument:
    document = await session.get(AssetDocument, document_id)
    if document is None:
        raise DomainError(status_code=404, detail="Document not found")
    return document


async def _link(
    session: AsyncSession,
    target: AttachmentTarget,
    target_id: uuid.UUID,
    document_id: uuid.UUID,
) -> AssetDocumentLink | None:
    column = _link_column(target)
    return (
        await session.exec(
            select(AssetDocumentLink).where(
                column == target_id, col(AssetDocumentLink.document_id) == document_id
            )
        )
    ).first()


async def attach_document(
    session: AsyncSession,
    target: AttachmentTarget,
    target_id: uuid.UUID,
    document_id: uuid.UUID,
) -> dict[str, Any]:
    await _check_target(session, target, target_id)
    document = await _get_document(session, document_id)
    if await _link(session, target, target_id, document_id):
        raise DomainError(status_code=409, detail="Document is already attached")
    session.add(
        AssetDocumentLink(document_id=document_id, **_target_values(target, target_id))
    )
    await commit(session)
    await session.refresh(document)
    return _document_public(document)


async def detach_document(
    session: AsyncSession,
    target: AttachmentTarget,
    target_id: uuid.UUID,
    document_id: uuid.UUID,
) -> None:
    """Remove the attachment; a document attached nowhere else is deleted."""
    link = await _link(session, target, target_id, document_id)
    if link is None:
        raise DomainError(status_code=404, detail="Document is not attached here")
    await session.delete(link)
    await commit(session)
    await purge_orphans(session, Orphans(document_ids={document_id}))


async def update_document(
    session: AsyncSession, document_id: uuid.UUID, body: DocumentUpdate
) -> dict[str, Any]:
    document = await _get_document(session, document_id)
    document.title = body.title
    document.document_type = body.document_type
    document.document_date = body.document_date
    await commit(session)
    await session.refresh(document)
    links = (
        await session.exec(
            select(func.count())
            .select_from(AssetDocumentLink)
            .where(col(AssetDocumentLink.document_id) == document_id)
        )
    ).one()
    return _document_public(document, links)


async def document_content(session: AsyncSession, document_id: uuid.UUID) -> Response:
    """The stored file, or the file fetched from Paperless (not kept)."""
    document = await _get_document(session, document_id)
    if document.storage == "paperless" and document.paperless_document_id:
        paperless = await _paperless(session)
        file = await paperless.download(
            document.paperless_document_id, get_settings().ASSET_DOCUMENT_MAX_BYTES
        )
        return _file_response(file.content, file.content_type, document.title)
    if document.storage != "local" or not document.sha256:
        raise DomainError(status_code=409, detail="This document is an external link")
    return await storage.blob_response(
        storage.blob_key(DOCUMENTS, document.sha256),
        document.filename or "document",
        document.content_type or "application/octet-stream",
    )


# Paperless-ngx: documents stay there; the app keeps id, title, date and link.


async def _paperless(session: AsyncSession) -> Paperless:
    paperless = await paperless_client(session)
    if paperless is None:
        raise DomainError(status_code=409, detail="Paperless is not configured")
    return paperless


PREVIEW_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def _file_response(
    content: bytes, content_type: str, name: str, *, inline: bool = False
) -> Response:
    """A file fetched from Paperless: downloads as attachment (like stored
    documents); only raster previews are shown inline."""
    filename = re.sub(r"[\x00-\x1f/\\]+", "_", name).strip() or "document"
    if content_type == "application/pdf" and not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    disposition = "inline" if inline else "attachment"
    return Response(
        content,
        media_type=content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=utf-8''{quote(filename[:120])}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


async def paperless_search(
    session: AsyncSession, q: str | None, limit: int
) -> dict[str, Any]:
    """Paperless documents for attaching, marked if already attached."""
    found = await (await _paperless(session)).search(q, limit)
    known = dict(
        (
            await session.exec(
                select(AssetDocument.paperless_document_id, AssetDocument.id).where(
                    col(AssetDocument.paperless_document_id).in_(
                        [item.id for item in found]
                    )
                )
            )
        ).all()
    )
    return {
        "data": [
            {**item.model_dump(), "attached_document_id": known.get(item.id)}
            for item in found
        ]
    }


async def attach_paperless(
    session: AsyncSession,
    target: AttachmentTarget,
    target_id: uuid.UUID,
    body: PaperlessAttach,
    actor: User,
) -> dict[str, Any]:
    """Attach a Paperless document; one known already is attached again
    (one invoice for several assets), not duplicated."""
    await _check_target(session, target, target_id)
    existing = (
        await session.exec(
            select(AssetDocument).where(
                col(AssetDocument.paperless_document_id) == body.paperless_document_id
            )
        )
    ).first()
    if existing is not None:
        return await attach_document(session, target, target_id, existing.id)
    record = await (await _paperless(session)).document(body.paperless_document_id)
    document = AssetDocument(
        storage="paperless",
        paperless_document_id=record.id,
        url=record.url,
        filename=record.filename,
        title=record.title,
        document_type=body.document_type,
        document_date=record.created,
        uploaded_by_id=actor.id,
    )
    session.add(document)
    await session.flush()
    session.add(
        AssetDocumentLink(document_id=document.id, **_target_values(target, target_id))
    )
    await commit(session)
    await session.refresh(document)
    return _document_public(document)


async def refresh_paperless(
    session: AsyncSession, document_id: uuid.UUID
) -> dict[str, Any]:
    """Take title, date, file name and link from Paperless again."""
    document = await _get_document(session, document_id)
    if document.storage != "paperless" or not document.paperless_document_id:
        raise DomainError(status_code=409, detail="Not a Paperless document")
    record = await (await _paperless(session)).document(document.paperless_document_id)
    document.title = record.title
    document.document_date = record.created or document.document_date
    document.filename = record.filename
    document.url = record.url
    await commit(session)
    await session.refresh(document)
    links = (
        await session.exec(
            select(func.count())
            .select_from(AssetDocumentLink)
            .where(col(AssetDocumentLink.document_id) == document_id)
        )
    ).one()
    return _document_public(document, links)


async def document_thumbnail(session: AsyncSession, document_id: uuid.UUID) -> Response:
    """Preview image of a Paperless document."""
    document = await _get_document(session, document_id)
    if document.storage != "paperless" or not document.paperless_document_id:
        raise DomainError(status_code=409, detail="No preview for this document")
    thumb = await (await _paperless(session)).thumbnail(document.paperless_document_id)
    if thumb.content_type not in PREVIEW_TYPES:
        raise DomainError(status_code=502, detail="Paperless returned no image")
    return _file_response(thumb.content, thumb.content_type, "preview", inline=True)

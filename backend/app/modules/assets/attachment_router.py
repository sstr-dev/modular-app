"""Images and documents of assets and models.

Reading needs assets:read; uploading, editing, attaching and removing need
assets:write. Registered before the main asset router, whose `/assets/{id}`
would otherwise catch `/assets/documents`.
"""

import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, UploadFile
from starlette.responses import Response

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.modules.assets import attachments, remote_image
from app.modules.assets.schemas import (
    AttachmentTarget,
    CompanyPublic,
    DocumentPublic,
    DocumentsPublic,
    DocumentType,
    DocumentUpdate,
    ImageFetch,
    ImagePublic,
    ImagesPublic,
    ImageTarget,
    ImageUpdate,
    PaperlessAttach,
    PaperlessDocuments,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(require_permission("assets:read"))],
    responses={401: _error("Authentication required"), 403: _error("Access denied")},
)
Writer = Annotated[User, Depends(require_permission("assets:write"))]
TARGET = "/attachments/{target}/{target_id}"
NOT_FOUND: dict[int | str, dict[str, Any]] = {404: _error("Not found")}
UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {
    404: _error("Asset or model not found"),
    413: _error("File too large"),
    422: _error("Unsupported or empty file"),
}
FILE_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/octet-stream": {}}},
    404: _error("Not found"),
}


# Images


@router.get(f"{TARGET}/images", response_model=ImagesPublic, summary="List images")
async def list_images(
    target: ImageTarget, target_id: uuid.UUID, session: SessionDep
) -> Any:
    """Images of an asset or model; for an asset also its model's (`inherited`).
    The primary image comes first."""
    return await attachments.list_images(session, target, target_id)


@router.post(
    f"{TARGET}/images",
    response_model=ImagePublic,
    status_code=201,
    summary="Upload image",
    responses=UPLOAD_ERRORS,
)
async def upload_image(
    target: ImageTarget,
    target_id: uuid.UUID,
    file: UploadFile,
    session: SessionDep,
    user: Writer,
    thumbnail: UploadFile | None = None,
    caption: Annotated[str | None, Form(max_length=255)] = None,
    width: Annotated[int | None, Form(ge=1, le=20000)] = None,
    height: Annotated[int | None, Form(ge=1, le=20000)] = None,
) -> Any:
    """Upload a JPEG, PNG or WebP image with an optional thumbnail. The first
    image of an asset or model becomes its primary image."""
    try:
        return await attachments.add_image(
            session,
            target,
            target_id,
            source=file.file,
            filename=file.filename,
            thumbnail=thumbnail.file if thumbnail else None,
            caption=(caption or "").strip() or None,
            width=width,
            height=height,
            actor=user,
        )
    finally:
        await file.close()
        if thumbnail:
            await thumbnail.close()


@router.patch(
    "/images/{image_id}",
    response_model=ImagePublic,
    summary="Update image",
    responses=NOT_FOUND,
)
async def update_image(
    image_id: uuid.UUID, body: ImageUpdate, session: SessionDep, _user: Writer
) -> Any:
    """Change caption, order or the primary image (unsets the previous one)."""
    return await attachments.update_image(session, image_id, body)


@router.delete(
    "/images/{image_id}", status_code=204, summary="Delete image", responses=NOT_FOUND
)
async def delete_image(image_id: uuid.UUID, session: SessionDep, _user: Writer) -> None:
    """Delete an image; its file is removed once nothing else uses it."""
    await attachments.delete_image(session, image_id)


@router.get(
    "/images/{image_id}/content",
    response_class=Response,
    summary="Download image",
    responses=FILE_RESPONSE,
)
async def get_image_content(
    image_id: uuid.UUID,
    session: SessionDep,
    thumbnail: Annotated[bool, Query()] = False,
) -> Response:
    """The image file, or its thumbnail (falls back to the full image)."""
    return await attachments.image_content(session, image_id, thumbnail)


# Company logos


@router.put(
    "/companies/{company_id}/logo",
    response_model=CompanyPublic,
    summary="Upload company logo",
    responses=UPLOAD_ERRORS,
)
async def upload_logo(
    company_id: uuid.UUID, file: UploadFile, session: SessionDep, _user: Writer
) -> Any:
    """Store a small logo (JPEG, PNG or WebP, at most 1 MiB); the browser
    downsizes it first. Replaces the previous logo."""
    try:
        company = await attachments.set_logo(session, company_id, file.file)
    finally:
        await file.close()
    return {**company.model_dump(), "has_logo": True}


@router.delete(
    "/companies/{company_id}/logo",
    response_model=CompanyPublic,
    summary="Remove company logo",
    responses=NOT_FOUND,
)
async def delete_logo(company_id: uuid.UUID, session: SessionDep, _user: Writer) -> Any:
    """Remove the logo."""
    company = await attachments.delete_logo(session, company_id)
    return {**company.model_dump(), "has_logo": False}


@router.get(
    "/companies/{company_id}/logo",
    response_class=Response,
    summary="Download company logo",
    responses=FILE_RESPONSE,
)
async def get_logo(company_id: uuid.UUID, session: SessionDep) -> Response:
    """The logo image."""
    return await attachments.logo_content(session, company_id)


# Documents


@router.get("/documents", response_model=DocumentsPublic, summary="List documents")
async def list_documents(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Any:
    """All documents, newest first, e.g. to attach an existing invoice."""
    return await attachments.list_documents(session, q, skip, limit)


@router.get(
    f"{TARGET}/documents",
    response_model=DocumentsPublic,
    summary="List attached documents",
    responses=NOT_FOUND,
)
async def list_target_documents(
    target: AttachmentTarget, target_id: uuid.UUID, session: SessionDep
) -> Any:
    """Documents of an asset or model; for an asset also its model's (`inherited`)."""
    return await attachments.target_documents(session, target, target_id)


@router.post(
    f"{TARGET}/documents",
    response_model=DocumentPublic,
    status_code=201,
    summary="Add document",
    responses=UPLOAD_ERRORS,
)
async def add_document(
    target: AttachmentTarget,
    target_id: uuid.UUID,
    session: SessionDep,
    user: Writer,
    file: UploadFile | None = None,
    url: Annotated[str | None, Form(max_length=1024)] = None,
    title: Annotated[str | None, Form(max_length=255)] = None,
    document_type: Annotated[DocumentType | None, Form()] = None,
    document_date: Annotated[date | None, Form()] = None,
) -> Any:
    """Upload a file or store a link (exactly one). The title defaults to the
    file name or link."""
    try:
        return await attachments.add_document(
            session,
            target,
            target_id,
            source=file.file if file else None,
            filename=file.filename if file else None,
            content_type=file.content_type if file else None,
            url=(url or "").strip() or None,
            title=(title or "").strip() or None,
            document_type=document_type,
            document_date=document_date,
            actor=user,
        )
    finally:
        if file:
            await file.close()


@router.get(
    "/paperless/documents",
    response_model=PaperlessDocuments,
    summary="Search Paperless",
    responses={
        409: _error("Paperless is not configured"),
        502: _error("Paperless failed"),
    },
)
async def search_paperless(
    session: SessionDep,
    _user: Writer,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Any:
    """Paperless documents to attach (full-text search; without text the
    newest). Needs assets:write, since it shows Paperless content."""
    return await attachments.paperless_search(session, q, limit)


@router.post(
    f"{TARGET}/documents/paperless",
    response_model=DocumentPublic,
    status_code=201,
    summary="Attach Paperless document",
    responses={
        404: _error("Target or Paperless document not found"),
        409: _error("Paperless is not configured or already attached"),
        502: _error("Paperless failed"),
    },
)
async def attach_paperless(
    target: AttachmentTarget,
    target_id: uuid.UUID,
    body: PaperlessAttach,
    session: SessionDep,
    user: Writer,
) -> Any:
    """Reference a Paperless document (no copy); title and date come from
    Paperless."""
    return await attachments.attach_paperless(session, target, target_id, body, user)


@router.post(
    "/documents/{document_id}/refresh",
    response_model=DocumentPublic,
    summary="Refresh Paperless document",
    responses={
        **NOT_FOUND,
        409: _error("Not a Paperless document"),
        502: _error("Paperless failed"),
    },
)
async def refresh_paperless(
    document_id: uuid.UUID, session: SessionDep, _user: Writer
) -> Any:
    """Take title, date and link from Paperless again."""
    return await attachments.refresh_paperless(session, document_id)


@router.get(
    "/documents/{document_id}/thumbnail",
    summary="Document preview",
    response_class=Response,
    responses={
        200: {"content": {"image/webp": {}}},
        **NOT_FOUND,
        409: _error("No preview"),
        502: _error("Paperless failed"),
    },
)
async def get_document_thumbnail(
    document_id: uuid.UUID, session: SessionDep
) -> Response:
    """Preview image of a Paperless document (fetched, not stored)."""
    return await attachments.document_thumbnail(session, document_id)


@router.post(
    f"{TARGET}/documents/{{document_id}}",
    response_model=DocumentPublic,
    status_code=201,
    summary="Attach existing document",
    responses={**NOT_FOUND, 409: _error("Already attached")},
)
async def attach_document(
    target: AttachmentTarget,
    target_id: uuid.UUID,
    document_id: uuid.UUID,
    session: SessionDep,
    _user: Writer,
) -> Any:
    """Attach a document that already exists (e.g. one invoice for several assets)."""
    return await attachments.attach_document(session, target, target_id, document_id)


@router.delete(
    f"{TARGET}/documents/{{document_id}}",
    status_code=204,
    summary="Detach document",
    responses=NOT_FOUND,
)
async def detach_document(
    target: AttachmentTarget,
    target_id: uuid.UUID,
    document_id: uuid.UUID,
    session: SessionDep,
    _user: Writer,
) -> None:
    """Remove the document here; it is deleted when attached nowhere else."""
    await attachments.detach_document(session, target, target_id, document_id)


@router.put(
    "/documents/{document_id}",
    response_model=DocumentPublic,
    summary="Update document",
    responses=NOT_FOUND,
)
async def update_document(
    document_id: uuid.UUID, body: DocumentUpdate, session: SessionDep, _user: Writer
) -> Any:
    """Change title, type and date (applies wherever it is attached)."""
    return await attachments.update_document(session, document_id, body)


@router.get(
    "/documents/{document_id}/content",
    response_class=Response,
    summary="Download document",
    responses={**FILE_RESPONSE, 409: _error("External link, nothing stored")},
)
async def get_document_content(document_id: uuid.UUID, session: SessionDep) -> Response:
    """The stored file as a download (Paperless documents are fetched from
    Paperless, not kept)."""
    return await attachments.document_content(session, document_id)


@router.post(
    "/attachments/fetch-image",
    summary="Load image from address",
    response_class=Response,
    responses={
        200: {"content": {"image/*": {}}},
        413: _error("Image too large"),
        422: _error("Not a public image address"),
        502: _error("The image could not be loaded"),
    },
)
async def fetch_image(body: ImageFetch, _user: Writer) -> Response:
    """Fetch an image from a public web address and return it, so the browser
    can downsize and upload it like a local file (most hosts block direct
    browser access). Private and internal addresses are refused."""
    content, kind = await remote_image.fetch(body.url)
    return Response(content=content, media_type=kind)

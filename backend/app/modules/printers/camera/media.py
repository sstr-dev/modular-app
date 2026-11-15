"""Stored camera images and timelapses of prints."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlmodel import col, func, select
from starlette.responses import Response

from app.core import storage
from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.camera.capture import MJPEG, NAMESPACE
from app.modules.printers.models import PrintMedia
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/print-media",
    tags=["printers"],
    dependencies=[
        Depends(require_permission("printers:read")),
        Depends(require_permission("printers:details")),
    ],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "video/mp4": "mp4",
    MJPEG: "mjpeg",
}


class PrintMediaPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    job_id: uuid.UUID
    camera_id: str
    camera_name: str
    kind: str
    media_type: str
    size: int
    frames: int | None
    created_at: datetime


@router.get("", response_model=list[PrintMediaPublic])
async def list_media(
    session: SessionDep,
    job_id: Annotated[list[uuid.UUID], Query(max_length=200)],
) -> Any:
    """Snapshots and timelapses of the given prints."""
    return (
        await session.exec(
            select(PrintMedia)
            .where(col(PrintMedia.job_id).in_(job_id))
            .order_by(col(PrintMedia.kind), col(PrintMedia.camera_name))
        )
    ).all()


async def _media(session: SessionDep, media_id: uuid.UUID) -> PrintMedia:
    media = await session.get(PrintMedia, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    return media


@router.get(
    "/{media_id}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "video/mp4": {}}}},
)
async def download_media(media_id: uuid.UUID, session: SessionDep) -> Response:
    media = await _media(session, media_id)
    name = f"{media.kind}-{media.camera_name}-{media.job_id}".replace("/", "-")
    extension = EXTENSIONS.get(media.media_type, "bin")
    return await storage.blob_response(
        storage.blob_key(NAMESPACE, media.sha256),
        f"{name}.{extension}",
        media.media_type,
    )


@router.delete(
    "/{media_id}",
    status_code=204,
    dependencies=[Depends(get_current_active_superuser)],
)
async def delete_media(media_id: uuid.UUID, session: SessionDep) -> None:
    media = await _media(session, media_id)
    sha256 = media.sha256
    await session.delete(media)
    await commit(session)
    others = (
        await session.exec(
            select(func.count())
            .select_from(PrintMedia)
            .where(PrintMedia.sha256 == sha256)
        )
    ).one()
    if not others:
        await storage.get_store().delete(storage.blob_key(NAMESPACE, sha256))

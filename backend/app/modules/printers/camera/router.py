"""Camera proxy: configuration (superuser) and images (printer details)."""

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any
from urllib.parse import urljoin, urlsplit

from fastapi import APIRouter, Depends, HTTPException
from starlette.responses import Response, StreamingResponse

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers.camera import config
from app.modules.printers.camera.config import (
    MAX_CAMERAS,
    CameraInput,
    CameraPublic,
    CameraStored,
    CameraSuggestion,
    Rotation,
)
from app.modules.printers.camera.feed import (
    CameraError,
    Feed,
    content_type,
    hub,
    probe,
)
from app.modules.printers.models import Printer
from app.modules.rbac.dependencies import require_permission

# Frames sent to one viewer per second at most (bandwidth).
MAX_FPS = 10
BOUNDARY = "frame"
NO_STORE = {"Cache-Control": "no-store"}

router = APIRouter(
    prefix="/printer-cameras",
    tags=["printers"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)
admin = [Depends(get_current_active_superuser)]
viewer = [
    Depends(require_permission("printers:read")),
    Depends(require_permission("printers:details")),
]
IMAGE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"image/jpeg": {}}, "description": "Camera image"}
}


async def _printer(session: SessionDep, printer_id: uuid.UUID) -> Printer:
    printer = await session.get(Printer, printer_id)
    if printer is None:
        raise HTTPException(status_code=404, detail="Printer not found")
    return printer


def _unreachable(exc: CameraError) -> DomainError:
    return DomainError(status_code=502, detail=str(exc))


def _camera(printer: Printer, camera_id: str) -> CameraStored:
    camera = config.find(printer.cameras, camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    return camera


async def _feed(session: SessionDep, printer_id: uuid.UUID, camera_id: str) -> Feed:
    printer = await _printer(session, printer_id)
    camera = _camera(printer, camera_id)
    try:
        source = config.source(camera, camera.password)
    except CameraError as exc:
        raise _unreachable(exc) from exc
    return hub.feed((printer.id, camera.id), source)


@router.get("/{printer_id}", response_model=list[CameraPublic], dependencies=admin)
async def read_cameras(printer_id: uuid.UUID, session: SessionDep) -> Any:
    printer = await _printer(session, printer_id)
    return [config.public(camera) for camera in config.stored(printer.cameras)]


async def _save(
    session: SessionDep,
    printer: Printer,
    body: CameraInput,
    previous: CameraStored | None,
    camera_id: str,
) -> CameraPublic:
    try:
        entry = config.to_store(body, previous, camera_id)
    except ValueError as exc:
        raise DomainError(status_code=422, detail=str(exc)) from exc
    cameras = [cam.model_dump() for cam in config.stored(printer.cameras)]
    index = next((i for i, cam in enumerate(cameras) if cam["id"] == camera_id), None)
    if index is None:
        cameras.append(entry)
    else:
        cameras[index] = entry
    printer.cameras = cameras
    session.add(printer)
    await commit(session)
    hub.drop(printer.id, camera_id)
    return config.public(CameraStored.model_validate(entry))


@router.post(
    "/{printer_id}", response_model=CameraPublic, status_code=201, dependencies=admin
)
async def create_camera(
    printer_id: uuid.UUID, body: CameraInput, session: SessionDep
) -> Any:
    printer = await _printer(session, printer_id)
    if len(config.stored(printer.cameras)) >= MAX_CAMERAS:
        raise DomainError(
            status_code=409, detail=f"A printer has at most {MAX_CAMERAS} cameras"
        )
    return await _save(session, printer, body, None, config.new_id())


@router.put(
    "/{printer_id}/{camera_id}", response_model=CameraPublic, dependencies=admin
)
async def update_camera(
    printer_id: uuid.UUID, camera_id: str, body: CameraInput, session: SessionDep
) -> Any:
    """Change a camera; its stored password is kept unless one is sent ("" removes)."""
    printer = await _printer(session, printer_id)
    previous = _camera(printer, camera_id)
    return await _save(session, printer, body, previous, camera_id)


@router.delete("/{printer_id}/{camera_id}", status_code=204, dependencies=admin)
async def delete_camera(
    printer_id: uuid.UUID, camera_id: str, session: SessionDep
) -> None:
    printer = await _printer(session, printer_id)
    _camera(printer, camera_id)
    printer.cameras = [
        cam.model_dump()
        for cam in config.stored(printer.cameras)
        if cam.id != camera_id
    ]
    session.add(printer)
    await commit(session)
    hub.drop(printer.id, camera_id)


@router.post(
    "/{printer_id}/test",
    dependencies=admin,
    response_class=Response,
    responses=IMAGE,
)
async def test_camera(
    printer_id: uuid.UUID,
    body: CameraInput,
    session: SessionDep,
    camera_id: str | None = None,
) -> Response:
    """One image with an unsaved configuration; without a password in the body
    the stored one of `camera_id` is used."""
    printer = await _printer(session, printer_id)
    previous = config.find(printer.cameras, camera_id) if camera_id else None
    try:
        if body.password is None and previous and previous.password:
            source = config.source(body, previous.password)
        else:
            source = config.source(body, None)
            if body.password is not None:
                source = replace(source, password=body.password or None)
        frame = await probe(source)
    except CameraError as exc:
        raise _unreachable(exc) from exc
    return Response(frame, media_type=content_type(frame), headers=NO_STORE)


@router.get(
    "/{printer_id}/moonraker",
    response_model=list[CameraSuggestion],
    dependencies=admin,
)
async def moonraker_webcams(printer_id: uuid.UUID, session: SessionDep) -> Any:
    """Webcams configured in Moonraker (e.g. crowsnest), for the camera form."""
    from app.modules.printers.inventory.base import request_json

    printer = await _printer(session, printer_id)
    base = str(printer.provider_parms.get("url") or "")
    if printer.provider != "moonraker" or not base:
        raise DomainError(status_code=409, detail="Not a Moonraker printer")
    key = printer.provider_parms.get("api_key")
    body = await request_json(
        "Moonraker",
        "GET",
        f"{base.rstrip('/')}/server/webcams/list",
        timeout=10,
        headers={"X-Api-Key": str(key)} if key else {},
    )
    # Relative URLs are served by the web server on the printer's host.
    parts = urlsplit(base)
    host = f"{parts.scheme}://{parts.hostname}/"
    result = []
    for cam in (body or {}).get("result", {}).get("webcams", []):
        if not isinstance(cam, dict) or cam.get("enabled") is False:
            continue
        rotation: Rotation = (
            cam["rotation"] if cam.get("rotation") in (90, 180, 270) else 0
        )
        result.append(
            CameraSuggestion(
                name=str(cam.get("name") or "Webcam"),
                stream_url=urljoin(host, cam["stream_url"])
                if cam.get("stream_url")
                else None,
                snapshot_url=urljoin(host, cam["snapshot_url"])
                if cam.get("snapshot_url")
                else None,
                rotation=rotation,
                flip_horizontal=bool(cam.get("flip_horizontal")),
                flip_vertical=bool(cam.get("flip_vertical")),
            )
        )
    return result


@router.get(
    "/{printer_id}/{camera_id}/snapshot",
    dependencies=viewer,
    response_class=Response,
    responses=IMAGE,
)
async def snapshot(
    printer_id: uuid.UUID, camera_id: str, session: SessionDep
) -> Response:
    """Current camera image (at most a few seconds old)."""
    feed = await _feed(session, printer_id, camera_id)
    try:
        frame = await feed.snapshot()
    except CameraError as exc:
        raise _unreachable(exc) from exc
    return Response(frame, media_type=content_type(frame), headers=NO_STORE)


def _part(frame: bytes) -> bytes:
    head = (
        f"--{BOUNDARY}\r\nContent-Type: {content_type(frame)}\r\n"
        f"Content-Length: {len(frame)}\r\n\r\n"
    )
    return head.encode() + frame + b"\r\n"


@router.get(
    "/{printer_id}/{camera_id}/stream",
    dependencies=viewer,
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {f"multipart/x-mixed-replace; boundary={BOUNDARY}": {}},
            "description": "MJPEG stream (one connection to the camera for all viewers)",
        }
    },
)
async def stream(
    printer_id: uuid.UUID, camera_id: str, session: SessionDep
) -> StreamingResponse:
    """Live MJPEG stream; parts carry Content-Type and Content-Length."""
    frames = (await _feed(session, printer_id, camera_id)).frames()
    try:
        first = await anext(frames)
    except (CameraError, StopAsyncIteration) as exc:
        await frames.aclose()
        raise _unreachable(CameraError(str(exc) or "Camera changed")) from exc

    async def body() -> AsyncIterator[bytes]:
        last = time.monotonic()
        try:
            yield _part(first)
            async for frame in frames:
                now = time.monotonic()
                if now - last < 1 / MAX_FPS:
                    continue
                last = now
                yield _part(frame)
        finally:
            await frames.aclose()

    return StreamingResponse(
        body(),
        media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
        headers=NO_STORE,
    )

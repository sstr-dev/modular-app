"""Print file library: upload, metadata, download and agent access."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from starlette.responses import Response

from app.core import storage
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.printers import costs, print_files
from app.modules.printers.schemas import (
    PrintFilePublic,
    PrintFilesPublic,
    PrintFileUpdate,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

router = APIRouter(
    prefix="/print-files",
    tags=["print_files"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
)
Reader = Annotated[User, Depends(require_permission("printers:read"))]
Operator = Annotated[User, Depends(require_permission("printers:operate"))]


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


async def file_response(item) -> Response:
    try:
        return await storage.blob_response(
            print_files.blob_key(item), item.filename, "text/x-gcode"
        )
    except DomainError as exc:
        raise HTTPException(
            status_code=404, detail="Print file content is missing"
        ) from exc


@router.get("/", response_model=PrintFilesPublic)
async def list_files(
    session: SessionDep,
    _user: Reader,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=128)] = None,
) -> Any:
    """Uploaded print files, newest first; search matches name, model, material.

    `estimated_cost` covers one plate with the default power and hourly rate.
    """
    page = await print_files.list_files(session, skip, limit, search)
    ctx = await costs.load_context(session)
    page["data"] = [
        {**item.model_dump(), "estimated_cost": costs.file_estimate(ctx, item)}
        for item in page["data"]
    ]
    return page


@router.post("/", response_model=PrintFilePublic, status_code=201)
async def upload_file(file: UploadFile, session: SessionDep, user: Operator) -> Any:
    """Upload a .gcode file; slicer metadata is read from its comments."""
    try:
        return await domain_call(
            print_files.create_file(session, file.filename, file.file, user.email)
        )
    finally:
        await file.close()


@router.get("/{file_id}", response_model=PrintFilePublic)
async def get_file(file_id: uuid.UUID, session: SessionDep, _user: Reader) -> Any:
    return await domain_call(print_files.get_file(session, file_id))


@router.patch("/{file_id}", response_model=PrintFilePublic)
async def update_file(
    file_id: uuid.UUID, body: PrintFileUpdate, session: SessionDep, _user: Operator
) -> Any:
    return await domain_call(print_files.update_file(session, file_id, body))


@router.delete("/{file_id}", response_model=Message)
async def delete_file(
    file_id: uuid.UUID, session: SessionDep, _user: Operator
) -> Message:
    await domain_call(print_files.delete_file(session, file_id))
    return Message(message="Print file deleted")


@router.get("/{file_id}/download", response_class=FileResponse)
async def download(file_id: uuid.UUID, session: SessionDep, _user: Reader) -> Response:
    """Download for signed-in users."""
    return await file_response(
        await domain_call(print_files.get_file(session, file_id))
    )


@router.get("/{file_id}/content", response_class=FileResponse, include_in_schema=False)
async def agent_content(
    file_id: uuid.UUID,
    session: SessionDep,
    token: Annotated[str, Query(max_length=256)],
) -> Response:
    """Download for agents with a short-lived signed token from a send command."""
    if not print_files.verify_token(file_id, token):
        raise HTTPException(status_code=403, detail="Invalid or expired download token")
    return await file_response(
        await domain_call(print_files.get_file(session, file_id))
    )

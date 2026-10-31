import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import service
from app.modules.printers.schemas import (
    PrinterCreate,
    PrinterPublic,
    PrintersPublic,
    PrinterUpdate,
)

router = APIRouter(
    prefix="/printers",
    tags=["printers"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/", response_model=PrintersPublic)
async def list_printers(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    group: Annotated[str | None, Query(max_length=128)] = None,
) -> Any:
    """List printer inventory with editable settings, excluding credentials."""
    return await service.list_printers(session, skip, limit, group)


@router.post("/", response_model=PrinterPublic, status_code=201)
async def create_printer(body: PrinterCreate, session: SessionDep) -> Any:
    return await domain_call(service.create_printer(session, body))


@router.get("/{printer_id}", response_model=PrinterPublic)
async def get_printer(printer_id: uuid.UUID, session: SessionDep) -> Any:
    return await domain_call(service.get_printer(session, printer_id))


@router.put("/{printer_id}", response_model=PrinterPublic)
async def update_printer(
    printer_id: uuid.UUID, body: PrinterUpdate, session: SessionDep
) -> Any:
    """Replace manual fields with a version check; preserve detected fields.

    Omitted/null provider_parms keeps existing connection configuration.
    merge_provider_parms merges provided settings for the same provider.
    Changing provider or variant requires explicit parameters.
    """
    return await domain_call(service.update_printer(session, printer_id, body))


@router.delete("/{printer_id}", response_model=Message)
async def delete_printer(printer_id: uuid.UUID, session: SessionDep) -> Message:
    await domain_call(service.delete_printer(session, printer_id))
    return Message(message="Printer deleted")

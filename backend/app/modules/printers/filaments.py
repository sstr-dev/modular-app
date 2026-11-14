"""Filament library: canonical materials and colors.

Everyone with printers:read can read the library; only superusers change it.
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.printers import service
from app.modules.printers.models import FilamentColor, FilamentType
from app.modules.printers.schemas import (
    FilamentColorInput,
    FilamentColorPublic,
    FilamentLibrary,
    FilamentTypeCosts,
    FilamentTypeInput,
    FilamentTypePublic,
)
from app.modules.rbac.dependencies import require_permission

router = APIRouter(
    prefix="/filaments",
    tags=["filaments"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
admin = [Depends(get_current_active_superuser)]


async def domain_call(awaitable):
    try:
        return await awaitable
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/",
    response_model=FilamentLibrary,
    dependencies=[Depends(require_permission("printers:read"))],
)
async def read_library(session: SessionDep) -> Any:
    """All filament types and colors, ordered by name."""
    return await service.filament_library(session)


@router.post(
    "/types", response_model=FilamentTypePublic, status_code=201, dependencies=admin
)
async def create_type(body: FilamentTypeInput, session: SessionDep) -> Any:
    return await domain_call(service.create_filament_type(session, body.name))


@router.patch("/types/{type_id}", response_model=FilamentTypePublic, dependencies=admin)
async def update_type_costs(
    type_id: uuid.UUID, body: FilamentTypeCosts, session: SessionDep
) -> Any:
    """Price per kg and density for costs; low-stock threshold for spools."""
    item = await session.get(FilamentType, type_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Filament type not found")
    item.price_per_kg = body.price_per_kg
    item.density = body.density
    item.low_stock_g = body.low_stock_g
    session.add(item)
    await commit(session)
    return item


@router.delete("/types/{type_id}", response_model=Message, dependencies=admin)
async def delete_type(type_id: uuid.UUID, session: SessionDep) -> Message:
    """Delete a type and its colors; printers keep the stored names."""
    await domain_call(service.delete_filament(session, FilamentType, type_id))
    return Message(message="Filament type deleted")


@router.post(
    "/colors", response_model=FilamentColorPublic, status_code=201, dependencies=admin
)
async def create_color(body: FilamentColorInput, session: SessionDep) -> Any:
    return await domain_call(
        service.create_filament_color(session, body.type_id, body.name, body.hex_color)
    )


@router.delete("/colors/{color_id}", response_model=Message, dependencies=admin)
async def delete_color(color_id: uuid.UUID, session: SessionDep) -> Message:
    await domain_call(service.delete_filament(session, FilamentColor, color_id))
    return Message(message="Filament color deleted")
